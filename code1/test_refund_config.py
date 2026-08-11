import sys
import os

# 将项目根目录加入路径，以便导入 app 中的函数
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    from app import get_all_configs, format_rsa_key
    from alipay import AliPay
except ImportError as e:
    print(f"Import Error: {e}")
    sys.exit(1)

def test_config():
    print("--- Starting Alipay Config Validation ---")
    configs = get_all_configs()
    
    appid = configs.get('alipay_appid')
    private_key_raw = configs.get('alipay_private_key')
    public_key_raw = configs.get('alipay_public_key')
    
    if not all([appid, private_key_raw, public_key_raw]):
        print("[ERROR] Missing basic config values in database")
        print(f"appid: {'OK' if appid else 'MISSING'}")
        print(f"private_key: {'OK' if private_key_raw else 'MISSING'}")
        print(f"public_key: {'OK' if public_key_raw else 'MISSING'}")
        return

    print(f"[INFO] Config values found. AppID: {appid}")
    
    # Test public key formatting
    try:
        public_key_str = format_rsa_key(public_key_raw, 'public')
        print("[INFO] Public key formatted successfully")
    except Exception as e:
        print(f"[ERROR] Public key formatting failed: {e}")
        return

    # Test private key formatting
    try:
        private_key_options = format_rsa_key(private_key_raw, 'private')
        print(f"[INFO] Private key formatted. Options type: {type(private_key_options)}")
    except Exception as e:
        print(f"[ERROR] Private key formatting failed: {e}")
        return

    # Test AliPay instantiation and signing (The exact logic in execute_payment_refund)
    alipay_success = False
    if isinstance(private_key_options, dict):
        for fmt_name, fmt_val in private_key_options.items():
            try:
                print(f"[INFO] Trying private key format: {fmt_name}")
                alipay = AliPay(
                    appid=appid,
                    app_private_key_string=fmt_val,
                    alipay_public_key_string=public_key_str,
                    sign_type='RSA2'
                )
                # This is where execute_payment_refund fails
                alipay.sign_data({'test': 'test'})
                print(f"[SUCCESS] Format {fmt_name} works perfectly!")
                alipay_success = True
                break
            except Exception as e:
                print(f"[DEBUG] Format {fmt_name} failed: {str(e)}")
    
    if not alipay_success:
        print("\n[RESULT] ALL private key formats failed the sign_data test.")
        print("This confirms why 'Alipay config invalid' is appearing in logs.")
    else:
        print("\n[RESULT] Config is valid. The issue might be elsewhere (e.g. transaction_id).")

if __name__ == "__main__":
    test_config()
