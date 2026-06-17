import sys
import os

# Add webapp to path
sys.path.append(os.path.join(os.getcwd(), 'webapp'))

try:
    from app.services.invoices import prepare_document, extract_invoice_data_gemini, persist_invoice_data
    print("Imports successful: prepare_document, extract_invoice_data_gemini, persist_invoice_data found in app.services.invoices")
    
    # Optional: Inspect signatures or presence
    import inspect
    print(f"prepare_document signature: {inspect.signature(prepare_document)}")
    print(f"extract_invoice_data_gemini signature: {inspect.signature(extract_invoice_data_gemini)}")
    print(f"persist_invoice_data signature: {inspect.signature(persist_invoice_data)}")

except ImportError as e:
    print(f"ImportError: {e}")
    sys.exit(1)
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)
