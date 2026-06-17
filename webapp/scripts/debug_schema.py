import sys
import os
import json
import argparse

# Add parent directory to path to allow importing app
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app
from app.services.db_custom_fields import build_invoice_schema

def main():
    parser = argparse.ArgumentParser(description="Debug Gemini Invoice Schema Generation")
    parser.add_argument("processor_id", help="Processor UUID")
    parser.add_argument("user_id", help="User/Owner UUID")
    
    args = parser.parse_args()
    
    app = create_app()
    
    with app.app_context():
        # print(f"Generating schema for Processor: {args.processor_id}, User: {args.user_id}...", file=sys.stderr)
        try:
            schema = build_invoice_schema(processor_id=args.processor_id, owner_id=args.user_id)
            print(json.dumps(schema, indent=2, ensure_ascii=False))
        except Exception as e:
            print(f"Error generating schema: {e}", file=sys.stderr)
            sys.exit(1)

if __name__ == "__main__":
    main()
