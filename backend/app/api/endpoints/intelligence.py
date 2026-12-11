from fastapi import APIRouter

router = APIRouter(tags=["intelligence"])


@router.post("/athena/model-catalogue/refresh")
def refresh_model_catalogue():
    # Application bearer authentication is enforced by the API middleware.
    from app.llm.provider import refresh_nvidia_catalogue

    return {"status": refresh_nvidia_catalogue()}

# These compatibility endpoints do not exercise the canonical mission path.
@router.get("/athena/status")
def athena_status():
    return {"status": "unknown", "service": "athena"}

@router.get("/planner/status")
def planner_status():
    return {"status": "unknown", "service": "planner"}

@router.get("/executor/status")
def executor_status():
    return {"status": "unknown", "service": "executor"}

@router.get("/memory/status")
def memory_status():
    return {"status": "unknown", "service": "memory"}
