from fastapi import APIRouter, Request

from app.domain.models import LongTermProfilePublic

router = APIRouter(prefix="/learner-profile")


@router.get("")
async def get_profile(request: Request) -> LongTermProfilePublic:
    return await request.app.state.profile_repo.get_profile()


@router.post("/reset")
async def reset_profile(request: Request) -> LongTermProfilePublic:
    return await request.app.state.profile_repo.reset_profile()
