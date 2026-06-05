from aiogram import Router

from app.bot.handlers import admin, common, coordinator, delete_profile, helpdesk, menus, profile_settings, registration, volunteer


def setup_routers() -> Router:
    root = Router()
    root.include_router(common.router)
    # Админские FSM (события/смены) — выше остальных, чтобы шаги не перехватывались.
    root.include_router(coordinator.router)
    root.include_router(admin.router)
    root.include_router(delete_profile.router)
    root.include_router(registration.router)
    root.include_router(helpdesk.router)
    root.include_router(menus.router)
    root.include_router(profile_settings.router)
    root.include_router(volunteer.router)
    return root
