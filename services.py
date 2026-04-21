import asyncio
from typing import Dict, Tuple, Optional, List

import httpx
from fastapi import HTTPException, status
from sqlalchemy import desc, asc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from models import ProfileModel, generate_uuid7, get_age_group


# ISO 2-letter code to full country name mapping
COUNTRY_MAP = {
    "AO": "Angola", "BJ": "Benin", "BW": "Botswana", "BF": "Burkina Faso",
    "BI": "Burundi", "CM": "Cameroon", "CV": "Cape Verde", "CF": "Central African Republic",
    "TD": "Chad", "KM": "Comoros", "CG": "Republic of the Congo", "CD": "DR Congo",
    "CI": "Côte d'Ivoire", "DJ": "Djibouti", "EG": "Egypt", "GQ": "Equatorial Guinea",
    "ER": "Eritrea", "SZ": "Eswatini", "ET": "Ethiopia", "GA": "Gabon",
    "GM": "Gambia", "GH": "Ghana", "GN": "Guinea", "GW": "Guinea-Bissau",
    "KE": "Kenya", "LS": "Lesotho", "LR": "Liberia", "LY": "Libya",
    "MG": "Madagascar", "MW": "Malawi", "ML": "Mali", "MR": "Mauritania",
    "MU": "Mauritius", "MA": "Morocco", "MZ": "Mozambique", "NA": "Namibia",
    "NE": "Niger", "NG": "Nigeria", "RW": "Rwanda", "ST": "Sao Tome and Principe",
    "SN": "Senegal", "SC": "Seychelles", "SL": "Sierra Leone", "SO": "Somalia",
    "ZA": "South Africa", "SS": "South Sudan", "SD": "Sudan", "TZ": "Tanzania",
    "TG": "Togo", "TN": "Tunisia", "UG": "Uganda", "EH": "Western Sahara",
    "ZM": "Zambia", "ZW": "Zimbabwe", "US": "United States", "GB": "United Kingdom",
    "FR": "France", "DE": "Germany", "CA": "Canada", "AU": "Australia",
    "JP": "Japan", "CN": "China", "IN": "India", "BR": "Brazil",
    "DZ": "Algeria"
}


class ExternalAPIService:
    """Service for fetching data from external APIs."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def fetch_all(self, name: str) -> Dict:
        urls = {
            "genderize": f"https://api.genderize.io?name={name}",
            "agify": f"https://api.agify.io?name={name}",
            "nationalize": f"https://api.nationalize.io?name={name}"
        }

        try:
            gender_resp, age_resp, nation_resp = await asyncio.wait_for(
                asyncio.gather(
                    self.client.get(urls["genderize"]),
                    self.client.get(urls["agify"]),
                    self.client.get(urls["nationalize"])
                ),
                timeout=10.0
            )
        except asyncio.TimeoutError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "External API request timeout"}
            )
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "External API error"}
            )

        gender_data = self._validate_genderize(gender_resp)
        age_data = self._validate_agify(age_resp)
        nation_data = self._validate_nationalize(nation_resp)

        countries = nation_data.get("country", [])
        if not countries:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Nationalize returned an invalid response"}
            )
        
        top_country = max(countries, key=lambda x: x.get("probability", 0))
        country_code = top_country.get("country_id", "UNKNOWN")

        return {
            "gender": gender_data["gender"].lower(),
            "gender_probability": gender_data["probability"],
            "age": age_data["age"],
            "age_group": get_age_group(age_data["age"]),
            "country_id": country_code,
            "country_name": COUNTRY_MAP.get(country_code, country_code),
            "country_probability": top_country.get("probability", 0.0)
        }

    def _validate_genderize(self, response: httpx.Response) -> Dict:
        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Genderize returned an invalid response"}
            )
        data = response.json()
        if data.get("gender") is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Genderize returned an invalid response"}
            )
        return data

    def _validate_agify(self, response: httpx.Response) -> Dict:
        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Agify returned an invalid response"}
            )
        data = response.json()
        if data.get("age") is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Agify returned an invalid response"}
            )
        return data

    def _validate_nationalize(self, response: httpx.Response) -> Dict:
        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"status": "error", "message": "Nationalize returned an invalid response"}
            )
        return response.json()


class ProfileService:
    """Service for profile database operations with Stage 2 features."""

    ALLOWED_SORT_FIELDS = {"age", "created_at", "gender_probability"}

    @staticmethod
    def get_by_name(db: Session, name: str) -> Optional[ProfileModel]:
        """Get profile by name (assumes input is already normalized)."""
        normalized_name = name.strip().lower()
        return db.query(ProfileModel).filter(ProfileModel.name == normalized_name).first()

    @staticmethod
    def get_by_id(db: Session, profile_id: str) -> Optional[ProfileModel]:
        return db.query(ProfileModel).filter(ProfileModel.id == profile_id).first()

    @staticmethod
    def get_all_filtered(
        db: Session,
        gender: Optional[str] = None,
        country_id: Optional[str] = None,
        age_group: Optional[str] = None,
        min_age: Optional[int] = None,
        max_age: Optional[int] = None,
        min_gender_probability: Optional[float] = None,
        min_country_probability: Optional[float] = None,
        sort_by: Optional[str] = None,
        order: Optional[str] = "asc",
        page: int = 1,
        limit: int = 10,
    ) -> Tuple[List[ProfileModel], int]:
        """Get profiles with advanced filtering, sorting, and pagination."""
        
        # Validate pagination
        if page < 1 or limit < 1 or limit > 50:
            raise HTTPException(
                status_code=400,
                detail={"status": "error", "message": "Invalid query parameters"}
            )
        
        # Validate order
        if order not in ("asc", "desc"):
            raise HTTPException(
                status_code=400,
                detail={"status": "error", "message": "Invalid query parameters"}
            )
        
        # Validate sort field
        if sort_by and sort_by not in ProfileService.ALLOWED_SORT_FIELDS:
            raise HTTPException(
                status_code=400,
                detail={"status": "error", "message": "Invalid query parameters"}
            )
        
        query = db.query(ProfileModel)

        # Apply filters (case-sensitive since DB stores normalized values)
        if gender:
            query = query.filter(ProfileModel.gender == gender.lower())
        if country_id:
            query = query.filter(ProfileModel.country_id == country_id.upper())
        if age_group:
            query = query.filter(ProfileModel.age_group == age_group.lower())
        if min_age is not None:
            query = query.filter(ProfileModel.age >= min_age)
        if max_age is not None:
            query = query.filter(ProfileModel.age <= max_age)
        if min_gender_probability is not None:
            query = query.filter(ProfileModel.gender_probability >= min_gender_probability)
        if min_country_probability is not None:
            query = query.filter(ProfileModel.country_probability >= min_country_probability)

        # Efficient total count using subquery
        total = db.query(func.count()).select_from(query.subquery()).scalar() or 0

        # Apply sorting
        if sort_by:
            sort_column = getattr(ProfileModel, sort_by)
            if order == "desc":
                query = query.order_by(desc(sort_column))
            else:
                query = query.order_by(asc(sort_column))
        else:
            query = query.order_by(desc(ProfileModel.created_at))

        # Apply pagination
        offset = (page - 1) * limit
        query = query.offset(offset).limit(limit)

        return query.all(), total

    @staticmethod
    def create(db: Session, profile_data: Dict) -> Tuple[ProfileModel, bool]:
        """Create a new profile with race condition protection."""
        try:
            name = profile_data["name"].strip().lower()
            age = profile_data["age"]
            country_id = profile_data["country_id"].upper()
            
            new_profile = ProfileModel(
                id=generate_uuid7(),
                name=name,
                gender=profile_data["gender"].lower(),
                gender_probability=profile_data["gender_probability"],
                age=age,
                age_group=get_age_group(age),
                country_id=country_id,
                country_name=COUNTRY_MAP.get(country_id, country_id),
                country_probability=profile_data["country_probability"],
            )

            db.add(new_profile)
            db.commit()
            db.refresh(new_profile)
            return new_profile, False

        except IntegrityError:
            db.rollback()
            existing = ProfileService.get_by_name(db, profile_data["name"])
            return existing, True

    @staticmethod
    def delete(db: Session, profile: ProfileModel) -> None:
        db.delete(profile)
        db.commit()

