"""
VitaeCraft AI - Database & Authentication Manager
Author: MagicMike Development Team
Version: 2.2.0

Lightweight, robust, zero-rate-limit Auth and User Isolation engine.
Supports standalone HMAC-signed session tokens and persistent profile storage
with seamless Supabase cloud synchronization.
"""

import os
import sys
import json
import time
import uuid
import hmac
import base64
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Optional
from werkzeug.security import generate_password_hash, check_password_hash

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

APP_DIR = Path(__file__).parent
DEFAULT_PROFILE_PATH = APP_DIR / "profile_data.json"
USERS_FILE = APP_DIR / "users_db.json"
USER_PROFILES_FILE = APP_DIR / "user_profiles_db.json"

AUTH_SECRET = os.environ.get("SUPABASE_ANON_KEY", "vitaecraft-secret-token-key-2026-qa-engine")

# Supabase Cloud Client (Optional / Secondary Vault)
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = (
    os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    or os.environ.get("SUPABASE_ANON_KEY", "")
    or os.environ.get("SUPABASE_KEY", "")
)

supabase_client = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        from supabase import create_client, Client
        supabase_client: Optional[Client] = create_client(SUPABASE_URL, SUPABASE_KEY)
        print("[DBManager] Connected to Supabase Cloud Database.")
    except Exception as e:
        print(f"[DBManager Warning] Supabase client initialization failed: {e}")

def _load_json(path: Path, default_val: Any) -> Any:
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default_val
    return default_val

def _save_json(path: Path, data: Any) -> bool:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"[DBManager Error] Failed saving {path}: {e}")
        return False


class DBManager:
    @staticmethod
    def is_supabase_enabled() -> bool:
        return supabase_client is not None

    @staticmethod
    def _is_owner_username(username: str) -> bool:
        uname = (username or "").strip().lower()
        return any(k in uname for k in ["mmkosowski", "michal", "mike", "jablefthookcross"]) or uname == "tester_qa_2026"

    @classmethod
    def _fetch_user_from_supabase(cls, username: str) -> Optional[Dict[str, Any]]:
        if not cls.is_supabase_enabled():
            return None
        try:
            res = supabase_client.table("app_users").select("*").eq("username", username).limit(1).execute()
            if res.data and len(res.data) > 0:
                row = res.data[0]
                record = {
                    "id": str(row.get("id")),
                    "username": row.get("username", username),
                    "full_name": row.get("full_name", ""),
                    "password_hash": row.get("password_hash", ""),
                    "created_at": row.get("created_at", ""),
                }
                users_db = _load_json(USERS_FILE, {})
                users_db[username] = record
                _save_json(USERS_FILE, users_db)
                return record
        except Exception as e:
            print(f"[DBManager Warning] Supabase app_users read: {e}")
        return None

    @classmethod
    def _save_user_to_supabase(cls, record: Dict[str, Any]) -> bool:
        if not cls.is_supabase_enabled():
            return False
        try:
            supabase_client.table("app_users").upsert({
                "id": record["id"],
                "username": record["username"],
                "full_name": record.get("full_name", ""),
                "password_hash": record["password_hash"],
                "created_at": record.get("created_at", ""),
            }).execute()
            return True
        except Exception as e:
            print(f"[DBManager Warning] Supabase app_users write: {e}")
            return False

    @classmethod
    def create_token(cls, user_id: str, username: str) -> str:
        """Creates a tamper-proof HMAC-SHA256 signed session token."""
        payload = {
            "uid": user_id,
            "usr": username,
            "exp": int(time.time()) + (60 * 86400)  # 60 days validity
        }
        raw_bytes = json.dumps(payload).encode("utf-8")
        b64_payload = base64.urlsafe_b64encode(raw_bytes).decode("utf-8").rstrip("=")
        sig = hmac.new(AUTH_SECRET.encode("utf-8"), b64_payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{b64_payload}.{sig}"

    @classmethod
    def get_user_from_token(cls, token: str) -> Optional[Dict[str, Any]]:
        """Verifies session token signature and returns authenticated user metadata."""
        if not token or "." not in token:
            return None
        try:
            b64_payload, sig = token.rsplit(".", 1)
            expected_sig = hmac.new(AUTH_SECRET.encode("utf-8"), b64_payload.encode("utf-8"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None
            
            # Decode base64 padding
            padding = "=" * ((4 - len(b64_payload) % 4) % 4)
            raw_json = base64.urlsafe_b64decode((b64_payload + padding).encode("utf-8")).decode("utf-8")
            payload = json.loads(raw_json)
            
            if payload.get("exp", 0) < time.time():
                return None
            
            return {
                "id": payload.get("uid"),
                "email": payload.get("usr"),
                "username": payload.get("usr")
            }
        except Exception as e:
            return None

    @classmethod
    def register_user(cls, email_or_username: str, password: str, full_name: str = "") -> Dict[str, Any]:
        """Registers a user without external email dependencies or SMTP rate limits."""
        username = email_or_username.strip().lower()
        full_name_clean = full_name.strip()
        
        if not username or not password:
            return {"status": "error", "message": "Wprowadź login/e-mail oraz hasło."}
            
        if len(password) < 4:
            return {"status": "error", "message": "Hasło musi mieć co najmniej 4 znaki."}

        users_db = _load_json(USERS_FILE, {})
        if username in users_db or cls._fetch_user_from_supabase(username):
            return {"status": "error", "message": "Użytkownik o takim loginie już istnieje. Zaloguj się."}

        user_id = str(uuid.uuid4())
        pwd_hash = generate_password_hash(password)
        
        # Save user to local cache and Supabase Cloud
        user_record = {
            "id": user_id,
            "username": username,
            "full_name": full_name_clean,
            "password_hash": pwd_hash,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }
        users_db[username] = user_record
        _save_json(USERS_FILE, users_db)
        cls._save_user_to_supabase(user_record)

        # Initialize a clean, isolated starter profile for this new user (no data leakage)
        init_profile = {
            "personal_info": {
                "full_name": full_name_clean or "",
                "title": "",
                "email": username if "@" in username else "",
                "phone": "",
                "location": "",
                "linkedin": "",
                "github": "",
                "website": ""
            },
            "summary": "",
            "skills": [],
            "experience": [],
            "languages": [],
            "projects": [],
            "education": [],
            "certifications": []
        }
        
        cls.save_profile(init_profile, user_id=user_id)
        token = cls.create_token(user_id, username)

        return {
            "status": "success",
            "message": "Konto utworzone pomyślnie! Zalogowano automatycznie.",
            "user": {"id": user_id, "email": username, "username": username, "full_name": full_name_clean},
            "access_token": token
        }

    @classmethod
    def login_user(cls, email_or_username: str, password: str) -> Dict[str, Any]:
        """Authenticates user with username/password instantly."""
        username = email_or_username.strip().lower()
        if not username or not password:
            return {"status": "error", "message": "Wprowadź login/e-mail oraz hasło."}

        users_db = _load_json(USERS_FILE, {})
        user_record = users_db.get(username) or cls._fetch_user_from_supabase(username)

        if not user_record or not check_password_hash(user_record.get("password_hash", ""), password):
            return {"status": "error", "message": "Błędny login lub hasło."}

        token = cls.create_token(user_record["id"], username)
        return {
            "status": "success",
            "message": "Zalogowano pomyślnie!",
            "user": {
                "id": user_record["id"],
                "email": username,
                "username": username,
                "full_name": user_record.get("full_name", "")
            },
            "access_token": token
        }

    DEMO_PROFILE: Dict[str, Any] = {
        "personal_info": {
            "full_name": "Jan Kowalski (Profil Demo)",
            "title": "Software QA Engineer / Test Automation",
            "email": "kontakt.demo@przyklad.pl",
            "phone": "+48 000 000 000",
            "location": "Warszawa",
            "linkedin": "",
            "github": "https://github.com"
        },
        "summary": "Inżynier jakości oprogramowania z doświadczeniem w testach automatycznych (Playwright, TypeScript), testach API (Postman, REST) i weryfikacji relacyjnych baz danych. Profil demonstracyjny aplikacji VitaeCraft AI.",
        "skills": [
            {"category": "TEST AUTOMATION & QUALITY", "items": ["Playwright", "TypeScript", "E2E Testing", "CI/CD"]},
            {"category": "API & DATABASES", "items": ["REST API", "Postman", "SQL", "Swagger"]},
            {"category": "TOOLS & METHODOLOGIES", "items": ["Jira (Xray)", "Git", "Agile/Scrum", "TestRail"]}
        ],
        "experience": [
            {
                "position": "QA Automation Engineer",
                "company": "Przykładowa Firma IT Sp. z o.o.",
                "location": "Warszawa",
                "start_date": "2022",
                "end_date": "Obecnie",
                "highlights": [
                    "Projektowanie i automatyzacja testów E2E w oparciu o Playwright i TypeScript.",
                    "Weryfikacja kontraktów REST API z użyciem Postman i zapytań SQL.",
                    "Projektowanie scenariuszy testowych w Jira (Xray) oraz raportowanie błędów."
                ]
            }
        ],
        "languages": [
            {"language": "Polski", "level": "Ojczysty (Native)"},
            {"language": "Angielski", "level": "Biegły (B2+)"}
        ],
        "education": [],
        "certifications": []
    }

    @classmethod
    def get_empty_profile(cls, full_name: str = "", email: str = "") -> Dict[str, Any]:
        return {
            "personal_info": {
                "full_name": full_name,
                "title": "",
                "email": email,
                "phone": "",
                "location": "",
                "linkedin": "",
                "github": "",
                "website": ""
            },
            "summary": "",
            "skills": [],
            "experience": [],
            "languages": [],
            "projects": [],
            "education": [],
            "certifications": []
        }

    @classmethod
    def get_profile(cls, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Fetches master profile:
        - If user_id is provided, returns that user's profile from local DB or Supabase.
        - If the user is Michał Kosowski (admin / owner), loads the master profile_data.json.
        - If a newly registered user has no profile yet, returns a clean empty starter profile.
        - If guest (user_id is None), returns the anonymous DEMO_PROFILE (protecting private data).
        """
        if user_id:
            profiles_db = _load_json(USER_PROFILES_FILE, {})
            if user_id in profiles_db:
                return profiles_db[user_id]

            # Check if this user is the owner (Michał)
            users_db = _load_json(USERS_FILE, {})
            is_owner = False
            user_email = ""
            for uname, udata in users_db.items():
                if udata.get("id") == user_id:
                    user_email = uname
                    if cls._is_owner_username(uname):
                        is_owner = True
                    break

            # Sync check with Supabase first (preserves edits across ephemeral restarts)
            if cls.is_supabase_enabled():
                try:
                    res = supabase_client.table("profiles").select("*").eq("id", user_id).execute()
                    if res.data and len(res.data) > 0:
                        row = res.data[0]
                        prof = {
                            "personal_info": {
                                "full_name": row.get("full_name") or "",
                                "title": row.get("title") or "",
                                "email": row.get("email") or user_email,
                                "phone": row.get("phone") or "",
                                "location": row.get("location") or "",
                                "linkedin": row.get("linkedin") or "",
                                "github": row.get("github") or "",
                                "website": row.get("website") or ""
                            },
                            "summary": row.get("summary") or "",
                            "skills": row.get("skills") or [],
                            "experience": row.get("experience") or [],
                            "languages": row.get("languages") or [],
                            "projects": row.get("projects") or [],
                            "education": row.get("education") or [],
                            "certifications": row.get("certifications") or []
                        }
                        if not is_owner or prof.get("experience") or prof.get("summary"):
                            profiles_db[user_id] = prof
                            _save_json(USER_PROFILES_FILE, profiles_db)
                            return prof
                except Exception as e:
                    print(f"[DBManager Warning] Supabase profile read: {e}")

            if is_owner:
                master = _load_json(DEFAULT_PROFILE_PATH, {})
                profiles_db[user_id] = master
                _save_json(USER_PROFILES_FILE, profiles_db)
                return master

            empty_prof = cls.get_empty_profile(email=user_email)
            profiles_db[user_id] = empty_prof
            _save_json(USER_PROFILES_FILE, profiles_db)
            return empty_prof

        # Guest mode: Return DEMO_PROFILE so real personal data is never exposed publicly
        return json.loads(json.dumps(cls.DEMO_PROFILE))

    @classmethod
    def delete_profile(cls, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Cleans the user's base profile, allowing fresh CV upload or new data entry.
        Never touches the pristine template profile_data.json on disk!
        """
        empty_prof = cls.get_empty_profile()
        if user_id:
            profiles_db = _load_json(USER_PROFILES_FILE, {})
            profiles_db[user_id] = empty_prof
            _save_json(USER_PROFILES_FILE, profiles_db)

            if cls.is_supabase_enabled():
                try:
                    payload = {
                        "id": user_id,
                        "full_name": empty_prof["personal_info"]["full_name"],
                        "email": empty_prof["personal_info"]["email"],
                        "phone": empty_prof["personal_info"]["phone"],
                        "location": empty_prof["personal_info"]["location"],
                        "linkedin": "",
                        "github": empty_prof["personal_info"]["github"],
                        "summary": "",
                        "skills": [],
                        "experience": [],
                        "languages": empty_prof["languages"],
                        "education": [],
                        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")
                    }
                    supabase_client.table("profiles").upsert(payload).execute()
                except Exception as e:
                    print(f"[DBManager Warning] Supabase delete sync: {e}")
        return empty_prof

    @classmethod
    def save_profile(cls, profile_data: Dict[str, Any], user_id: Optional[str] = None) -> bool:
        """
        Saves master base profile data persistently:
        - Updates user-specific record in user_profiles_db.json and Supabase when user_id is provided.
        - Updates default profile_data.json only for guest mode (user_id is None).
        """
        if user_id:
            profiles_db = _load_json(USER_PROFILES_FILE, {})
            profiles_db[user_id] = profile_data
            _save_json(USER_PROFILES_FILE, profiles_db)

            if cls.is_supabase_enabled():
                try:
                    pinfo = profile_data.get("personal_info", {})
                    payload = {
                        "id": user_id,
                        "full_name": pinfo.get("full_name", ""),
                        "title": pinfo.get("title", ""),
                        "email": pinfo.get("email", ""),
                        "phone": pinfo.get("phone", ""),
                        "location": pinfo.get("location", "Warszawa"),
                        "linkedin": pinfo.get("linkedin", ""),
                        "github": pinfo.get("github", ""),
                        "summary": profile_data.get("summary", ""),
                        "skills": profile_data.get("skills", []),
                        "experience": profile_data.get("experience", []),
                        "languages": profile_data.get("languages", []),
                        "education": [],
                        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")
                    }
                    try:
                        supabase_client.table("profiles").upsert(payload).execute()
                    except Exception as col_err:
                        if "PGRST204" in str(col_err) or "title" in str(col_err):
                            payload.pop("title", None)
                            supabase_client.table("profiles").upsert(payload).execute()
                        else:
                            raise
                except Exception as e:
                    print(f"[DBManager Warning] Supabase save: {e}")
            return True

        # Guest mode: Do not mutate the server-side master profile file
        return True

    @classmethod
    def nuclear_cleanup(cls, preserve_owner: bool = True) -> Dict[str, Any]:
        """
        Nuklearne czyszczenie danych testowych (Nuclear Cleanup).
        Usuwa konta testowe, profile niebędące właścicielem, zapisane CV oraz pliki tymczasowe.
        Domyślnie zachowuje profil właściciela (Michał Kosowski / tester_qa_2026) oraz bazowy profile_data.json.
        """
        deleted_users = 0
        deleted_profiles = 0
        deleted_saved_cvs = 0
        deleted_temp_files = 0

        # 1. Czyszczenie kont użytkowników w users_db.json
        users_db = _load_json(USERS_FILE, {})
        new_users_db = {}
        owner_ids = set()
        deleted_user_ids = []

        for uname, udata in users_db.items():
            is_owner = cls._is_owner_username(uname)
            if preserve_owner and is_owner:
                new_users_db[uname] = udata
                if udata.get("id"):
                    owner_ids.add(udata.get("id"))
            else:
                deleted_users += 1
                if udata.get("id"):
                    deleted_user_ids.append(udata.get("id"))

        _save_json(USERS_FILE, new_users_db)

        # 2. Czyszczenie profili w user_profiles_db.json
        profiles_db = _load_json(USER_PROFILES_FILE, {})
        new_profiles_db = {}
        for uid, pdata in profiles_db.items():
            if preserve_owner and uid in owner_ids:
                new_profiles_db[uid] = pdata
            else:
                deleted_profiles += 1

        _save_json(USER_PROFILES_FILE, new_profiles_db)

        # 3. Czyszczenie lokalnego katalogu saved_cvs
        saved_cvs_dir = APP_DIR / "saved_cvs"
        if saved_cvs_dir.exists():
            for f in saved_cvs_dir.glob("*.json"):
                try:
                    f.unlink()
                    deleted_saved_cvs += 1
                except Exception as e:
                    print(f"[Nuclear Cleanup] Failed deleting {f}: {e}")

        # 4. Czyszczenie katalogu wyjściowego output/ oraz plików tymczasowych
        output_dir = APP_DIR / "output"
        if output_dir.exists():
            for f in output_dir.glob("*"):
                if f.is_file():
                    try:
                        f.unlink()
                        deleted_temp_files += 1
                    except Exception:
                        pass

        # 5. Czyszczenie Supabase (jeśli podłączona baza w chmurze)
        if cls.is_supabase_enabled():
            try:
                # Wyczyść zapisane CV testowe w chmurze
                supabase_client.table("saved_cvs").delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
            except Exception as e:
                print(f"[Nuclear Cleanup Supabase Warning] saved_cvs: {e}")

            try:
                # Wyczyść konta testowe w app_users (jeśli tabela istnieje)
                res_users = supabase_client.table("app_users").select("id, username").execute()
                to_del_ids = []
                for row in (res_users.data or []):
                    uname = row.get("username", "")
                    if not (preserve_owner and cls._is_owner_username(uname)):
                        to_del_ids.append(str(row.get("id")))
                if to_del_ids:
                    supabase_client.table("app_users").delete().in_("id", to_del_ids).execute()
                    deleted_user_ids.extend(to_del_ids)
            except Exception as e:
                print(f"[Nuclear Cleanup Supabase Warning] app_users: {e}")

            try:
                # Wyczyść profile testowe z Supabase profiles (zachowując właściciela)
                supabase_client.table("profiles").delete().like("email", "qa_test_%").execute()
                supabase_client.table("profiles").delete().like("email", "probe_%").execute()
                if deleted_user_ids:
                    unique_ids = [uid for uid in set(deleted_user_ids) if uid not in owner_ids]
                    if unique_ids:
                        supabase_client.table("profiles").delete().in_("id", unique_ids).execute()
            except Exception as e:
                print(f"[Nuclear Cleanup Supabase Warning] profiles: {e}")

        return {
            "status": "success",
            "message": "Nuklearne czyszczenie wykonane pomyślnie. Śmieci usunięte, stan zresetowany.",
            "details": {
                "users_deleted": deleted_users,
                "profiles_deleted": deleted_profiles,
                "saved_cvs_deleted": deleted_saved_cvs,
                "temp_files_deleted": deleted_temp_files,
                "preserve_owner": preserve_owner
            }
        }
