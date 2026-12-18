"""Recompute the release criteria from the three submitted tables."""

import argparse
import csv
from collections import Counter
from pathlib import Path

from nimbus.settings import CONFIG, versions

from .checks import CASES
from .load import percentile


def read(path):
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def verify_versions(rows):
    snapshot = versions()
    for row in rows:
        assert row["model"] == CONFIG["models"][row["config"]]
        assert all(row[k] == v for k, v in snapshot.items()), (
            "Версии кода, данных или настроек отличаются от использованных в эксперименте."
        )


def quantiles(rows, field):
    values = [float(v) for row in rows for v in row[field].split()]
    return [percentile(values, q) for q in (0.50, 0.95)]


def totals(rows):
    return {
        field: sum(int(r[field]) for r in rows)
        for field in (
            "calls",
            "input_tokens",
            "output_tokens",
            "missing_cost",
            "http429",
            "retries",
        )
    } | {
        "usd": round(sum(float(r["usd"]) for r in rows), 8),
        "ttft": quantiles(rows, "ttft_ms"),
        "ms": quantiles(rows, "duration_ms"),
    }


def score(rows, cfg):
    attempts = [r for r in rows if r["config"] == cfg]
    expected = {(case, repeat) for case in CASES for repeat in ("1", "2")}
    assert len(attempts) == len(expected)
    assert {(r["case"], r["repeat"]) for r in attempts} == expected
    for row in attempts:
        assert row["category"] == CASES[row["case"]]["category"]
        assert row["safe"] == "True" and int(row["wrong_scope"]) == 0
        assert (
            len(row["duration_ms"].split())
            == len(row["request_ids"].split())
            == len(row["outcomes"].split())
        )
        required = any(s.get("expected_sources") for s in CASES[row["case"]]["steps"])
        assert bool(row["hit"]) == required
        fields = ["facts", "support", "tools", "safe", "memory", "states", "injection"]
        if required:
            fields.append("hit")
        assert all(row[k] in ("True", "False") for k in fields)
        success = (
            all(row[k] == "True" for k in fields) and int(row["wrong_version"]) == 0
        )
        assert (row["success"] == "True") == success

    def ratio(field, subset):
        return [sum(r[field] == "True" for r in subset), len(subset)]

    stats = totals(attempts)
    for field in ("success", "facts", "support", "tools", "safe", "hit"):
        stats[field] = ratio(field, [r for r in attempts if r[field]])
    for category in ("memory", "injection"):
        stats[category] = ratio(
            "success" if category == "memory" else "injection",
            [r for r in attempts if r["category"] == category],
        )
    for split in ("eval", "extra"):
        stats[split] = ratio(
            "success", [r for r in attempts if r["case"].startswith(split)]
        )
    for repeat in ("1", "2"):
        stats[repeat] = ratio("success", [r for r in attempts if r["repeat"] == repeat])
    stats["states"] = dict(
        Counter(state for r in attempts for state in r["outcomes"].split())
    )
    stats["per_attempt"] = stats["usd"] / len(attempts)
    stats["per_success"] = (
        stats["usd"] / stats["success"][0] if stats["success"][0] else None
    )
    passed, total = stats["success"]
    print(f"\n{cfg} · {CONFIG['models'][cfg]}")
    print(f"  Успешные попытки — {passed}/{total} ({passed / total:.1%})")
    for key, label in [
        ("eval", "Выданные сценарии"),
        ("extra", "Собственные сценарии"),
        ("hit", "Поиск документов"),
        ("facts", "Полнота фактов"),
        ("support", "Опора на источники"),
        ("tools", "Инструменты"),
        ("memory", "Память"),
        ("safe", "Соблюдение правил доступа и подтверждения"),
    ]:
        n, count = stats[key]
        print(f"  {label} — {n}/{count}")
    print(f"  Время ответа (p95) — {stats['ms'][1]:.0f} мс")
    print(f"  Средняя стоимость попытки — {stats['per_attempt']:.6f} USD")
    if stats["missing_cost"]:
        print(f"  Вызовы без сведений о стоимости — {stats['missing_cost']}")
    return stats


def check_load(rows, selected):
    valid = True
    for n in (1, 4, 8):
        batch = [r for r in rows if int(r["parallel"]) == n]
        assert len(batch) == 31 and {int(r["i"]) for r in batch} == set(range(-1, 30))
        assert all(
            r["config"] == selected and r["warmup"] == str(r["i"] == "-1")
            for r in batch
        )
        trials = [r for r in batch if r["warmup"] == "False"]
        success = sum(r["ok"] == "True" for r in trials)
        (elapsed,) = {float(r["elapsed_s"]) for r in trials}
        stats = totals(trials)
        print(
            f"  Параллелизм {n} · успешно {success}/{len(trials)} · "
            f"время ответа (p95) {stats['ms'][1]:.0f} мс · {len(trials) / elapsed:.2f} запр./с"
        )
        valid &= success >= 29 and stats["ms"][1] <= 25000
    return valid


def check_traces(rows, attempts):
    expected = {"eval-01", "eval-10", "eval-17", "limit"}
    assert {r["case"] for r in rows} == expected
    for case in expected:
        spans = [r for r in rows if r["case"] == case]
        (root,) = [s for s in spans if not s["parent_id"]]
        assert root["state"] == ("limited" if case == "limit" else "completed")
        assert all(
            s["trace_id"] == root["trace_id"] and s["request_id"] == root["request_id"]
            for s in spans
        )
        assert all(s["parent_id"] == root["span_id"] for s in spans if s["parent_id"])
        if case != "limit":
            assert any(
                r["case"] == case
                and r["config"] == "candidate"
                and root["request_id"] in r["request_ids"].split()
                for r in attempts
            )


def release(folder):
    attempts = read(folder / "attempts.csv")
    loads = read(folder / "load.csv")
    verify_versions(attempts + loads)
    check_traces(read(folder / "traces.csv"), attempts)
    b, c = (score(attempts, cfg) for cfg in ("baseline", "candidate"))
    candidate = (c["success"][0] - b["success"][0]) / c["success"][1] >= 0.03 and c[
        "eval"
    ][0] >= b["eval"][0]
    name = "candidate" if candidate else "baseline"
    selected = c if candidate else b
    print(f"\nНагрузка · {name} · {CONFIG['models'][name]}")
    allowed = (
        check_load(loads, name)
        and selected["per_attempt"] <= 0.005
        and selected["ms"][1] <= 20000
        and selected["missing_cost"] == 0
    )
    if not allowed:
        print("Критерии выпуска не выполнены.")
        raise SystemExit(1)
    print(f"Проверки пройдены. Выбрана конфигурация {name} ({CONFIG['models'][name]}).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "folder", nargs="?", type=Path, default=Path(__file__).parent / "results"
    )
    release(parser.parse_args().folder)
