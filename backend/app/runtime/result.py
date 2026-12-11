from app.runtime.models import RuntimeResult

NO_ELIGIBLE_MODEL = 'Live intelligence unavailable: no eligible model is authorized for this request.'

def create_success(output: str) -> RuntimeResult:
    return RuntimeResult(success=True, output=output)

def create_error(error: str) -> RuntimeResult:
    return RuntimeResult(success=False, error=error)
