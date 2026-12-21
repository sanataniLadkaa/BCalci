from fastapi import FastAPI, Depends, HTTPException, status, Query
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from datetime import timedelta, date
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles

import schemas
import auth

app = FastAPI(title="Milk Tracker API")



from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    print("\n========== VALIDATION ERROR ==========")
    print("URL:", request.url)
    print("ERROR DETAILS:", exc.errors())
    print("======================================\n")

    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(exc.errors())}
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "Frontend"

app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR)),
    name="static"
)

# ====================== Pages ======================

@app.get("/")
def login_page():
    return FileResponse(FRONTEND_DIR / "login.html")

@app.get("/register")
def register_page():
    return FileResponse(FRONTEND_DIR / "register.html")

@app.get("/dashboard")
def dashboard_page():
    return FileResponse(FRONTEND_DIR / "dashboard.html")

# ====================== Auth ======================

@app.post("/register", response_model=schemas.UserResponse)
def register(user: schemas.UserCreate):

    try:
        print("1. Checking username")

        existing_username = auth.supabase.table("users") \
            .select("id") \
            .eq("username", user.username) \
            .execute()

        if existing_username.data:
            raise HTTPException(
                status_code=400,
                detail="Username already registered"
            )

        print("2. Checking email")

        existing_email = auth.supabase.table("users") \
            .select("id") \
            .eq("email", user.email) \
            .execute()

        if existing_email.data:
            raise HTTPException(
                status_code=400,
                detail="Email already registered"
            )

        print("3. Hashing password")

        hashed_password = auth.get_password_hash(user.password)

        print("4. Inserting into Supabase")

        response = auth.supabase.table("users").insert({
            "username": user.username,
            "email": str(user.email),
            "hashed_password": hashed_password
        }).execute()

        print("5. Supabase insert completed")

        if not response.data:
            raise HTTPException(
                status_code=500,
                detail="Failed to create user"
            )

        created_user = response.data[0]

        return {
            "id": created_user["id"],
            "username": created_user["username"],
            "email": created_user["email"]
        }

    except HTTPException:
        raise

    except Exception as e:
        print("REGISTRATION ERROR:", repr(e))
        raise HTTPException(
            status_code=500,
            detail="Registration failed. Check backend logs."
        )

@app.post("/login", response_model=schemas.Token)
def login(user: schemas.UserLogin):

    print("Login attempt:", user.username)

    response = auth.supabase.table("users") \
        .select("id, username, email, hashed_password") \
        .eq("username", user.username) \
        .execute()

    print("Database response:", response.data)

    if not response.data:
        print("ERROR: Username not found")
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password"
        )

    db_user = response.data[0]

    print("User found:", db_user["username"])

    password_valid = auth.verify_password(
        user.password,
        db_user["hashed_password"]
    )

    print("Password verification:", password_valid)

    if not password_valid:
        print("ERROR: Password does not match")
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password"
        )

    if user.remember_me:
        access_token_expires = timedelta(
            days=auth.REMEMBER_ME_EXPIRE_DAYS
        )
    else:
        access_token_expires = timedelta(
            minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    access_token = auth.create_access_token(
        data={"sub": db_user["username"]},
        expires_delta=access_token_expires
    )

    print("Login successful!")

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "username": db_user["username"]
    }

@app.get("/me", response_model=schemas.UserResponse)
def read_users_me(current_user: dict = Depends(auth.get_current_user)):
    return {
        "id": current_user["id"],
        "username": current_user["username"],
        "email": current_user["email"]
    }

# ====================== Milk Tracking ======================

class MilkEntryCreate(BaseModel):
    date: str          # Format: YYYY-MM-DD
    times: int

class MilkEntryResponse(BaseModel):
    id: int
    date: str
    times: int

@app.get("/milk-entries", response_model=List[MilkEntryResponse])
def get_milk_entries(
    year: int = Query(...),
    month: int = Query(...),
    current_user: dict = Depends(auth.get_current_user)
):
    # Get first and last day of the month
    start_date = f"{year}-{month:02d}-01"
    if month == 12:
        end_date = f"{year+1}-01-01"
    else:
        end_date = f"{year}-{month+1:02d}-01"

    response = auth.supabase.table("milk_entries")\
        .select("id, date, times")\
        .eq("user_id", current_user["id"])\
        .gte("date", start_date)\
        .lt("date", end_date)\
        .execute()

    return response.data or []

@app.post("/milk-entries", response_model=MilkEntryResponse)
def add_or_update_milk_entry(
    entry: MilkEntryCreate,
    current_user: dict = Depends(auth.get_current_user)
):
    if entry.times < 1:
        raise HTTPException(status_code=400, detail="Times must be at least 1")

    # Check if entry already exists for this date
    existing = auth.supabase.table("milk_entries")\
        .select("id")\
        .eq("user_id", current_user["id"])\
        .eq("date", entry.date)\
        .execute()

    if existing.data:
        # Update
        response = auth.supabase.table("milk_entries")\
            .update({"times": entry.times})\
            .eq("id", existing.data[0]["id"])\
            .execute()
    else:
        # Insert
        response = auth.supabase.table("milk_entries")\
            .insert({
                "user_id": current_user["id"],
                "date": entry.date,
                "times": entry.times
            }).execute()

    if not response.data:
        raise HTTPException(status_code=500, detail="Failed to save entry")

    return response.data[0]

@app.delete("/milk-entries/{entry_date}")
def delete_milk_entry(
    entry_date: str,
    current_user: dict = Depends(auth.get_current_user)
):
    response = auth.supabase.table("milk_entries")\
        .delete()\
        .eq("user_id", current_user["id"])\
        .eq("date", entry_date)\
        .execute()

    return {"message": "Deleted successfully"}