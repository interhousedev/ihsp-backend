"""The approved frame origins of LMS lessons."""

from app.interfaces.http.v1.lms_embed_origins.router import router

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [router]
