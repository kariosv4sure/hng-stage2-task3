import os
import uvicorn
import uuid
from contextlib import asynccontextmanager
from typing import Union, Optional

import httpx
from fastapi import FastAPI, HTTPException, status, Depends, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from config import engine, init_db, get_db
from models import (
    CreateProfileRequest,
    ProfileResponse,
    ProfileSummaryResponse,
    CreateSuccessResponse,
    ExistingSuccessResponse,
    GetSuccessResponse,
    ErrorResponse,
    PaginatedListResponse,
    validate_uuid7,
)
from services import ExternalAPIService, ProfileService
from parser import parse_query


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager - handles startup and shutdown."""
    init_db()
    app.state.http_client = httpx.AsyncClient(
        timeout=10.0,
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10)
    )
    yield
    await app.state.http_client.aclose()
    engine.dispose()


app = FastAPI(
    title="HNG Stage 2 - Intelligence Query Engine",
    description="Advanced filtering, sorting, pagination, and natural language search for demographic profiles",
    version="2.0.0",
    lifespan=lifespan
)

# CORS - Required for grading script
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Convert FastAPI validation errors to 400 with correct format."""
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"status": "error", "message": "Invalid query parameters"}
    )

@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    """Ensure error responses match spec: {status: error, message: ...}"""
    if isinstance(exc.detail, dict) and "status" in exc.detail:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.detail
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": "error", "message": str(exc.detail)}
    )


def validate_profile_id(profile_id: str) -> str:
    """Validate UUID format - raises 422 if invalid."""
    if not validate_uuid7(profile_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"status": "error", "message": "Invalid UUID format"}
        )
    return profile_id


# ============================================
# STAGE 1 ENDPOINTS (Maintained for compatibility)
# ============================================

@app.post(
    "/api/profiles",
    response_model=Union[CreateSuccessResponse, ExistingSuccessResponse],
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
    tags=["Profiles"]
)
async def create_profile(
    request: CreateProfileRequest,
    req: Request,
    db: Session = Depends(get_db)
):
    """
    Create a new profile from external APIs.
    
    Fetches data from Genderize, Agify, and Nationalize APIs.
    If profile with same name exists, returns existing one.
    """
    name = request.name

    try:
        existing = ProfileService.get_by_name(db, name)
        if existing:
            return ExistingSuccessResponse(
                status="success",
                message="Profile already exists",
                data=ProfileResponse.model_validate(existing)
            )

        api_service = ExternalAPIService(req.app.state.http_client)
        api_data = await api_service.fetch_all(name)
        api_data["name"] = name

        new_profile, already_existed = ProfileService.create(db, api_data)

        if already_existed:
            return ExistingSuccessResponse(
                status="success",
                message="Profile already exists",
                data=ProfileResponse.model_validate(new_profile)
            )

        return CreateSuccessResponse(
            status="success",
            data=ProfileResponse.model_validate(new_profile)
        )

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"status": "error", "message": "Internal server error"}
        )


# ============================================
# STAGE 2 ENDPOINTS
# ============================================

@app.get(
    "/api/profiles",
    response_model=PaginatedListResponse,
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse}
    },
    tags=["Profiles"]
)
async def get_all_profiles(
    # Basic filters
    gender: Optional[str] = Query(None, description="Filter by gender (male/female)"),
    country_id: Optional[str] = Query(None, description="Filter by 2-letter country code"),
    age_group: Optional[str] = Query(None, description="Filter by age group (child/teenager/adult/senior)"),
    # Range filters
    min_age: Optional[int] = Query(None, ge=0, description="Minimum age"),
    max_age: Optional[int] = Query(None, ge=0, description="Maximum age"),
    # Probability filters
    min_gender_probability: Optional[float] = Query(None, ge=0, le=1, description="Minimum gender probability"),
    min_country_probability: Optional[float] = Query(None, ge=0, le=1, description="Minimum country probability"),
    # Sorting
    sort_by: Optional[str] = Query(None, description="Sort field: age, created_at, gender_probability"),
    order: Optional[str] = Query("asc", description="Sort order: asc or desc"),
    # Pagination
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(10, ge=1, le=50, description="Items per page (max 50)"),
    db: Session = Depends(get_db)
):
    """
    Get all profiles with advanced filtering, sorting, and pagination.
    
    Example: /api/profiles?gender=male&country_id=NG&min_age=25&sort_by=age&order=desc&page=1&limit=10
    """
    try:
        profiles, total = ProfileService.get_all_filtered(
            db=db,
            gender=gender,
            country_id=country_id,
            age_group=age_group,
            min_age=min_age,
            max_age=max_age,
            min_gender_probability=min_gender_probability,
            min_country_probability=min_country_probability,
            sort_by=sort_by,
            order=order,
            page=page,
            limit=limit
        )
        
        data = [ProfileSummaryResponse.model_validate(p) for p in profiles]
        
        return PaginatedListResponse(
            status="success",
            page=page,
            limit=limit,
            total=total,
            data=data
        )

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"status": "error", "message": "Internal server error"}
        )


@app.get(
    "/api/profiles/search",
    response_model=PaginatedListResponse,
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse}
    },
    tags=["Search"]
)
async def search_profiles(
    q: str = Query(..., description="Natural language query (e.g., 'young males from nigeria')"),
    sort_by: Optional[str] = Query(None, description="Override sort field: age, created_at, gender_probability"),
    order: Optional[str] = Query("asc", description="Override sort order: asc or desc"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(10, ge=1, le=50, description="Items per page (max 50)"),
    db: Session = Depends(get_db)
):
    """
    Search profiles using natural language queries.
    
    Supported queries:
    - "young males" → gender=male, min_age=16, max_age=24
    - "females above 30" → gender=female, min_age=30
    - "people from angola" → country_id=AO
    - "adult males from kenya" → gender=male, age_group=adult, country_id=KE
    - "teenagers above 17" → age_group=teenager, min_age=17
    
    Query params (sort_by, order) override any parser-inferred sorting.
    """
    try:
        # Parse natural language query into filters
        filters = parse_query(q)
        
        # Use explicit sort params if provided, otherwise use defaults
        final_sort_by = sort_by or filters.get("sort_by")
        final_order = order or filters.get("order", "asc")
        
        # Get filtered results
        profiles, total = ProfileService.get_all_filtered(
            db=db,
            gender=filters.get("gender"),
            country_id=filters.get("country_id"),
            age_group=filters.get("age_group"),
            min_age=filters.get("min_age"),
            max_age=filters.get("max_age"),
            sort_by=final_sort_by,
            order=final_order,
            page=page,
            limit=limit
        )
        
        data = [ProfileSummaryResponse.model_validate(p) for p in profiles]
        
        return PaginatedListResponse(
            status="success",
            page=page,
            limit=limit,
            total=total,
            data=data
        )
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"status": "error", "message": str(e)}
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"status": "error", "message": "Internal server error"}
        )


@app.get(
    "/api/profiles/{profile_id}",
    response_model=GetSuccessResponse,
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    tags=["Profiles"]
)
async def get_profile(
    profile_id: str,
    db: Session = Depends(get_db)
):
    """Get a single profile by ID."""
    validate_profile_id(profile_id)

    profile = ProfileService.get_by_id(db, profile_id)

    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"status": "error", "message": "Profile not found"}
        )

    return GetSuccessResponse(
        status="success",
        data=ProfileResponse.model_validate(profile)
    )


@app.delete(
    "/api/profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    tags=["Profiles"]
)
async def delete_profile(
    profile_id: str,
    db: Session = Depends(get_db)
):
    """Delete a profile by ID."""
    validate_profile_id(profile_id)

    profile = ProfileService.get_by_id(db, profile_id)

    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"status": "error", "message": "Profile not found"}
        )

    ProfileService.delete(db, profile)


# ============================================
# HEALTH ENDPOINTS
# ============================================

@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "HNG Stage 2 - Intelligence Query Engine",
        "status": "running",
        "docs": "/docs",
        "endpoints": {
            "profiles": "/api/profiles",
            "search": "/api/profiles/search",
            "profile_detail": "/api/profiles/{id}"
        }
    }


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "healthy"}

# Check if this is already at the bottom of main.py
# If not, add it:
if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
