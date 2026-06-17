import argparse
import sys
import os

# Add the webapp directory to the python path so we can import app modules
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'webapp'))

try:
    from app import create_app
    from app.services import email_import
    from app.services import processor_info
except ImportError as e:
    print(f"Error importing app modules: {e}")
    print("Make sure you are running this script from the project root or the 'scripts' directory.")
    sys.exit(1)

def toggle_integration(processor_id, enable):
    app = create_app()
    with app.app_context():
        # 1. We need the owner_id. Try to fetch the processor info first.
        #    We mock owner_id because in a script context we are "admin/system".
        #    However, the service function might enforce RLS or check owner_id matching.
        #    Let's see if we can find the owner_id from the processor.
        
        try:
            # We use the internal/service role lookup if possible, or just standard lookup.
            # processor_info.get_one usually requires owner_id, so that might be tricky if we don't know it.
            # But let's try reading the 'processor_email_config' directly using the service role if we can,
            # or try to get config.
            
            # Use internal lookup which doesn't require owner_id
            config = email_import.get_config_by_processor_id_internal(processor_id)
            
            owner_id = None
            if config:
                owner_id = config.get("owner_id")
            
            if not owner_id:
                # If no config exists, we need to know the owner to create it.
                # Attempt to get it from processor_info
                # We need a way to find a processor without knowing the owner... 
                # Ideally, we would have a tool for this. 
                # For now, let's ask the user or just try to update if config exists.
                print("⚠ Config not found or owner_id missing. Attempting to locate processor...")
                pass
                
            if not owner_id and not config:
                 print("❌ Error: Email configuration does not exist for this processor.")
                 print("   Please create it via the UI first, or provide the owner_id (script enhancement required).")
                 return

            if not owner_id: 
                print("❌ Error: Could not determine owner_id.")
                return

            # Now toggle
            print(f"🔄 Setting email integration to {'ENABLED' if enable else 'DISABLED'} for processor {processor_id}...")
            updated_config = email_import.toggle_email_config(processor_id, enable, owner_id=owner_id)
            
            if updated_config.get("enabled") == enable:
                print(f"✅ Success! Integration is now {'ENABLED' if enable else 'DISABLED'}.")
                print(f"   Email Address: {updated_config.get('email_address')}")
            else:
                print("❌ Failed to update configuration.")
                
        except Exception as e:
            print(f"❌ An error occurred: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Enable/Disable Email Import for a Processor")
    parser.add_argument("processor_id", help="UUID of the processor")
    parser.add_argument("--enable", action="store_true", help="Enable the integration")
    parser.add_argument("--disable", action="store_true", help="Disable the integration")

    args = parser.parse_args()

    if args.enable and args.disable:
        print("Error: Cannot specify both --enable and --disable")
        sys.exit(1)
    
    if not args.enable and not args.disable:
        print("Error: Must specify either --enable or --disable")
        sys.exit(1)

    toggle_integration(args.processor_id, args.enable)
