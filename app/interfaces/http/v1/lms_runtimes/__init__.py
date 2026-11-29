"""Runtime asset store: admin management and the public runtime file routes."""

from app.interfaces.http.v1.lms_runtimes.router import admin_router, public_router

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [admin_router, public_router]
