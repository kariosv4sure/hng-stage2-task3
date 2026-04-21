import json
import sys
from sqlalchemy.exc import IntegrityError

from config import SessionLocal, init_db
from models import ProfileModel, generate_uuid7, get_age_group

def seed_profiles(json_file: str = "profiles_2026.json"):
    """Seed database with profiles from JSON file (optimized + safe)."""

    # Initialize DB
    init_db()
    db = SessionLocal()

    try:
        # Load JSON
        print(f"📂 Loading profiles from {json_file}...")
        with open(json_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        profiles = data.get("profiles", [])
        print(f"📊 Found {len(profiles)} profiles to seed")

        # Fetch existing names ONCE (prevents N+1 queries)
        existing_names = {
            name for (name,) in db.query(ProfileModel.name).all()
        }

        inserted = 0
        skipped = 0
        errors = 0

        for idx, profile_data in enumerate(profiles, 1):
            try:
                # Normalize name (ensures consistency with DB)
                name = profile_data["name"].strip().lower()

                # Skip duplicates fast (O(1) lookup)
                if name in existing_names:
                    skipped += 1
                    continue

                age = profile_data["age"]

                # Always compute age_group (don't trust input blindly)
                new_profile = ProfileModel(
                    id=generate_uuid7(),
                    name=name,
                    gender=profile_data["gender"],
                    gender_probability=profile_data["gender_probability"],
                    age=age,
                    age_group=get_age_group(age),
                    country_id=profile_data["country_id"],
                    country_name=profile_data["country_name"],
                    country_probability=profile_data["country_probability"],
                )

                db.add(new_profile)
                existing_names.add(name)
                inserted += 1

                # Commit every 100 ACTUAL inserts
                if inserted % 100 == 0:
                    db.commit()
                    print(f"  ✅ Committed {inserted} inserts...")

            except IntegrityError:
                db.rollback()
                skipped += 1
            except Exception as e:
                errors += 1
                print(f"  ❌ Error on profile {idx}: {e}")

                if errors > 10:
                    print("  🚨 Too many errors, aborting...")
                    sys.exit(1)

        # Final commit
        db.commit()

        # Summary
        print("\n" + "=" * 50)
        print("📈 SEEDING COMPLETE!")
        print("=" * 50)
        print(f"✅ Inserted: {inserted}")
        print(f"⏭️  Skipped (duplicates): {skipped}")
        print(f"❌ Errors: {errors}")
        print(f"📊 Total in DB: {db.query(ProfileModel).count()}")
        print("=" * 50)

    except FileNotFoundError:
        print(f"❌ Error: {json_file} not found!")
        sys.exit(1)

    except json.JSONDecodeError:
        print(f"❌ Error: {json_file} is not valid JSON!")
        sys.exit(1)

    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        db.rollback()
        sys.exit(1)

    finally:
        db.close()

if __name__ == "__main__":
    json_file = sys.argv[1] if len(sys.argv) > 1 else "profiles_2026.json"
    seed_profiles(json_file)

