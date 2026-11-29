"""Exam templates: admin management, authors' parameter schema, question frames."""

from app.interfaces.http.v1.lms_exam_templates.router import (
    admin_router,
    public_router,
)

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [admin_router, public_router]
