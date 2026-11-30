"""Student profiles of the student app: /v1/sp/students."""

from app.interfaces.http.v1.sp_students.router import router

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [router]
