from . import (
    create_ticket,
    get_account,
    get_service_status,
    get_ticket,
    propose,
    search_knowledge,
)

TOOLS = {
    "get_account": get_account,
    "get_service_status": get_service_status,
    "get_ticket": get_ticket,
    "create_ticket": create_ticket,
    "propose": propose,
    "search_knowledge": search_knowledge,
}
