from fastapi import APIRouter
from app.api.v1 import (
    health,
    monitoring,
    auth,
    users,
    territories,
    areas,
    employees,
    customers,
    outlet_proofs,
    visits,
    checkin_reviews,
    fos_assignments,
    geo,
    media,
    signatures,
    reports,
    requirement_forms,
    notifications,
    form_templates,
    invoices,
    payments,
    imports,
    collections,
    field_exceptions,
    dashboard,
    devices,
    location_proposals,
    brands,
    requirements,
    workday,
    organization,
    visit_planning,
    tally_integration,
    outlet_mapping,
    orders,
    account,
    security_audit,
    targets,
)

api_router = APIRouter()

api_router.include_router(health.router, tags=["health"])
api_router.include_router(monitoring.router)
api_router.include_router(auth.router)
api_router.include_router(account.router)
api_router.include_router(organization.router)
api_router.include_router(users.router)
api_router.include_router(security_audit.router)
api_router.include_router(devices.router)
api_router.include_router(territories.router)
api_router.include_router(areas.router)
api_router.include_router(employees.router)
# outlet_proofs MUST precede customers: its literal /customers/outlet-proofs paths would
# otherwise be captured by /customers/{customer_id}.
api_router.include_router(outlet_proofs.router)
api_router.include_router(customers.router)
api_router.include_router(location_proposals.router)
api_router.include_router(brands.router)
api_router.include_router(requirements.router)
api_router.include_router(orders.router)
api_router.include_router(workday.router)
api_router.include_router(visits.router)
api_router.include_router(checkin_reviews.router)
api_router.include_router(fos_assignments.router)
api_router.include_router(geo.router)
api_router.include_router(media.router)
api_router.include_router(signatures.router)
api_router.include_router(reports.router)
api_router.include_router(requirement_forms.router)
api_router.include_router(notifications.router)
api_router.include_router(form_templates.router)
api_router.include_router(invoices.router)
api_router.include_router(payments.router)
api_router.include_router(imports.router)
api_router.include_router(collections.router)
api_router.include_router(field_exceptions.router)
api_router.include_router(dashboard.router)
api_router.include_router(visit_planning.router)
api_router.include_router(targets.router)
api_router.include_router(tally_integration.router)
api_router.include_router(outlet_mapping.router)

