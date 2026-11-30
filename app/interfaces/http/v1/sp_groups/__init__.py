"""Groups directory of the student app: GET /v1/sp/groups."""

from app.interfaces.http.v1.sp_groups.router import router

from fastapi import APIRouter

ROUTERS: list[APIRouter] = [router]
