"""Student profiles and achievements of the student app: /v1/sp/*."""

from app.interfaces.http.v1.sp_students.achievements import router as me_router
from app.interfaces.http.v1.sp_students.router import router

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [router, me_router]
