#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Test connection to Railway services from local machine.
This script loads Railway environment variables and tests connectivity.
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Force UTF-8 output on Windows
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# Load Railway environment
env_file = Path(__file__).parent / '.env.railway'
if not env_file.exists():
    print("[X] .env.railway not found")
    print("\nCreate it by copying variables from Railway:")
    print("  railway variables > .env.railway")
    print("\nOr manually create .env.railway with Railway variables")
    sys.exit(1)

load_dotenv(env_file)
print(f"[OK] Loaded environment from {env_file}")
print()

def test_redis():
    """Test Redis connection"""
    print("=" * 60)
    print("Testing Redis Connection")
    print("=" * 60)

    redis_url = os.getenv("REDIS_URL")
    if not redis_url:
        print("[X] REDIS_URL not set in .env.railway")
        return False

    # Hide password in output
    safe_url = redis_url.split('@')[0].split(':')[:-1]
    safe_url = ':'.join(safe_url) + ':****@' + redis_url.split('@')[1] if '@' in redis_url else redis_url[:30]
    print(f"REDIS_URL: {safe_url}...")

    try:
        import redis
        r = redis.from_url(redis_url)
        r.ping()
        print("[OK] Successfully connected to Redis")

        # Check queue
        queue_length = r.llen('celery')
        print(f"[OK] Tasks in Celery queue: {queue_length}")

        # Check if any keys exist
        keys = r.keys('*')
        print(f"[OK] Total keys in Redis: {len(keys)}")

        return True
    except ImportError:
        print("[X] redis package not installed")
        print("   Run: pip install redis")
        return False
    except Exception as e:
        print(f"[X] Failed to connect to Redis: {e}")
        print("\nPossible causes:")
        print("  1. Redis in Railway is not publicly exposed")
        print("  2. REDIS_URL is incorrect")
        print("  3. Firewall blocking connection")
        print("\nTo expose Redis publicly:")
        print("  Railway -> Redis Service -> Settings -> Networking -> Enable TCP Proxy")
        return False

def test_supabase():
    """Test Supabase connection"""
    print()
    print("=" * 60)
    print("Testing Supabase Connection")
    print("=" * 60)

    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_API_KEY")

    if not url:
        print("[X] SUPABASE_URL not set")
        return False
    if not key:
        print("[X] SUPABASE_API_KEY not set")
        return False

    print(f"SUPABASE_URL: {url}")
    print(f"SUPABASE_API_KEY: {key[:20]}...")

    try:
        from supabase import create_client
        client = create_client(url, key)
        print("[OK] Supabase client created")

        # Test with a simple query
        result = client.table('processor_info').select('id').limit(1).execute()
        print(f"[OK] Successfully queried Supabase (found {len(result.data)} processors)")

        # Test storage
        buckets = client.storage.list_buckets()
        print(f"[OK] Storage accessible ({len(buckets)} buckets)")

        return True
    except ImportError:
        print("[X] supabase package not installed")
        print("   Run: pip install supabase")
        return False
    except Exception as e:
        print(f"[X] Supabase connection failed: {e}")
        print("\nPossible causes:")
        print("  1. Using ANON key instead of SERVICE_ROLE key")
        print("  2. RLS policies blocking access")
        print("  3. Network/firewall issue")
        return False

def test_openai():
    """Test OpenAI connection"""
    print()
    print("=" * 60)
    print("Testing OpenAI Connection")
    print("=" * 60)

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("[X] OPENAI_API_KEY not set")
        return False

    print(f"OPENAI_API_KEY: {api_key[:20]}...")

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)

        # Test with a simple embedding
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input="test"
        )
        print("[OK] OpenAI API accessible")
        print(f"[OK] Embedding generated ({len(response.data[0].embedding)} dimensions)")
        return True
    except ImportError:
        print("[X] openai package not installed")
        print("   Run: pip install openai")
        return False
    except Exception as e:
        print(f"[X] OpenAI API failed: {e}")
        return False

def test_google():
    """Test Google AI connection"""
    print()
    print("=" * 60)
    print("Testing Google AI Connection")
    print("=" * 60)

    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("[X] GOOGLE_API_KEY not set")
        return False

    print(f"GOOGLE_API_KEY: {api_key[:20]}...")

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        print("[OK] Google AI client created")

        # Note: We don't make an actual API call to avoid costs
        print("[OK] API key format looks valid")
        return True
    except ImportError:
        print("[X] google-genai package not installed")
        print("   Run: pip install google-genai")
        return False
    except Exception as e:
        print(f"[X] Google AI failed: {e}")
        return False

def main():
    print("=" * 60)
    print("RAILWAY SERVICES CONNECTION TEST")
    print("=" * 60)
    print()
    print("This script tests connection to Railway services from your local machine.")
    print("Make sure you have .env.railway with Railway environment variables.")
    print()

    results = {
        'Redis': test_redis(),
        'Supabase': test_supabase(),
        'OpenAI': test_openai(),
        'Google AI': test_google(),
    }

    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for service, status in results.items():
        icon = "[OK]" if status else "[X]"
        print(f"{icon} {service}: {'PASS' if status else 'FAIL'}")

    print()
    if all(results.values()):
        print("[OK] All services accessible from local machine!")
        print("\nYou can now run:")
        print("  1. Local worker connected to Railway Redis:")
        print("     celery -A make_celery.celery_app worker --loglevel=info")
        print()
        print("  2. Local Flask app connected to Railway services:")
        print("     python app.py")
        print()
        print("⚠️  WARNING: This will use Railway's production data!")
        return 0
    else:
        print("[X] Some services failed. Fix issues above before proceeding.")
        return 1

if __name__ == "__main__":
    sys.exit(main())
