import requests
import base64
import hashlib
import time
from Crypto.Cipher import AES
import re
import sys

# Configuration
ROUTER_IP = '192.168.1.1'
USERNAME = 'username'      # Replace with your username
PASSWORD = 'password'   # Replace with your password

# URLs
BASE_URL = f'http://{ROUTER_IP}'
LOGIN_PAGE_URL = f'{BASE_URL}/login.htm'
LOGIN_CGI_URL = f'{BASE_URL}/login.cgi'
REBOOT_PAGE_URL = f'{BASE_URL}/system_r.htm'
APPLY_CGI_URL = f'{BASE_URL}/apply_abstract.cgi'

# Headers
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
}

def decode_payload(b64_payload):
    """
    Decodes the base64 payload extracted from the hidden GIF.
    The extracted bytes contain:
    - Bytes 0-31: AES Key (32 bytes)
    - Bytes 32-47: AES IV (16 bytes)
    - Bytes 48+: Session Token (httoken)
    """
    try:
        raw_data = base64.b64decode(b64_payload)
        return {
            'aes_key': raw_data[:32],
            'aes_iv': raw_data[32:48],
            'token': raw_data[48:].decode('utf-8', errors='ignore')
        }
    except Exception as e:
        print(f"Error decoding payload: {e}")
        return None

def encrypt_aes(data, key, iv):
    """
    Encrypts data using AES-CBC with ZeroPadding (block size 16).
    Returns the result formatted as a percent-encoded hex string (%HH%HH...).
    """
    cipher = AES.new(key, AES.MODE_CBC, iv)
    
    # Zero Padding
    # Pad with \x00 until length is a multiple of 16
    # If length is already a multiple of 16, NO padding is added (based on router JS logic)
    pad_len = 0
    if len(data) % 16 != 0:
        pad_len = 16 - (len(data) % 16)
    
    padded_data = data.encode('utf-8') + (b'\x00' * pad_len)
    
    encrypted_bytes = cipher.encrypt(padded_data)
    
    # Format as %hh%hh... (lowercase hex to match browser)
    output = ""
    for b in encrypted_bytes:
        output += "%{:02x}".format(b)
    
    return output

def hash_password(password):
    """
    Hashes password using SHA512(MD5(password)).
    Note: The MD5 step returns a HEX string, which is then passed to SHA512.
    """
    # 1. MD5
    md5_hash = hashlib.md5(password.encode('utf-8')).hexdigest()
    
    # 2. SHA512 of the HEX string from step 1
    sha512_hash = hashlib.sha512(md5_hash.encode('utf-8')).hexdigest()
    
    return sha512_hash

def extract_payload_from_html(html_text):
    """
    Finds the hidden 1x1 GIF (img[title="spacer"]) and extracts the base64 payload.
    Uses regex to avoid bs4 dependency.
    """
    # Regex to find the spacer image tag and capture the src attribute
    match = re.search(r'<img[^>]+title=["\']?spacer["\']?[^>]+src=["\'](data:image/gif;base64,[^"\']+)["\']', html_text, re.IGNORECASE)
    
    if not match:
        match = re.search(r'<img[^>]+src=["\'](data:image/gif;base64,[^"\']+)["\'][^>]+title=["\']?spacer["\']?', html_text, re.IGNORECASE)
        
    if not match:
        print("   Debug: Could not find spacer image regex match.")
        return None
        
    src = match.group(1)
    
    if 'base64,' not in src:
        return None
        
    base64_full = src.split('base64,')[1]
    
    # The payload is appended to the 1x1 GIF.
    # The standard GIF header usually ends with "RAA7" (for ...AAAAIBRAA7).
    # We should search for this marker to be robust against header length variations.
    marker = "RAA7"
    idx = base64_full.find(marker)
    
    if idx != -1:
        # Start after the marker
        return base64_full[idx + len(marker):]
    else:
        # Fallback to hardcoded offset if marker not found (though unlikely for this router)
        if len(base64_full) > 56:
            return base64_full[56:]
            
    return None

def main():
    session = requests.Session()
    session.headers.update(HEADERS)
    
    print("1. Fetching Login Page...")
    try:
        resp = session.get(LOGIN_PAGE_URL)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"Failed to load login page: {e}")
        return

    # Debug: Print cookies set by the login page
    print(f"   Cookies received: {dict(session.cookies)}")
    
    payload_b64 = extract_payload_from_html(resp.text)
    if not payload_b64:
        print("Error: Could not find auth payload in login page.")
        return
    
    print(f"   Debug - Payload B64: {payload_b64[:50]}...")
        
    auth_data = decode_payload(payload_b64)
    if not auth_data:
        return
    
    print(f"   Token extracted: {auth_data['token']}")
    print(f"   AES Key (hex): {auth_data['aes_key'].hex()}")
    print(f"   AES IV (hex):  {auth_data['aes_iv'].hex()}")
    
    # 2. Perform Login
    print("\n2. Logging in...")
    
    # IMPORTANT: The router's login form has maxLength="16" for both username and password.
    # The browser silently truncates input to 16 characters, so we must do the same.
    username_truncated = USERNAME[:16]
    password_truncated = PASSWORD[:16]
    
    hashed_user = hash_password(username_truncated)
    hashed_pwd = hash_password(password_truncated)
    
    login_data = {
        'usr': hashed_user,
        'pws': hashed_pwd,
        'httoken': auth_data['token']
    }
    
    try:
        # Note: Referer header is often checked by routers
        headers = {
            'Referer': LOGIN_PAGE_URL,
            'Origin': BASE_URL,
            'Content-Type': 'application/x-www-form-urlencoded'
        }
        
        # Add 'popup=1' cookie which is set by JS in the browser
        session.cookies.set('popup', '1')
        
        print(f"   Debug - Username (truncated to 16): '{username_truncated}'")
        print(f"   Debug - Password (truncated to 16): '{password_truncated}'")
        print(f"   Debug - Hashed User: {hashed_user[:32]}...")
        print(f"   Debug - Hashed Pwd:  {hashed_pwd[:32]}...")
        print(f"   Debug - Token: {auth_data['token']}")
        print(f"   Debug - POST URL: {LOGIN_CGI_URL}")
        print(f"   Debug - Cookies being sent: {dict(session.cookies)}")
        
        resp = session.post(LOGIN_CGI_URL, data=login_data, headers=headers)
        print(f"   Login Status: {resp.status_code}")
        print(f"   Response URL: {resp.url}")
        
        # Check if login was successful
        # If we are still on login page, authentication failed
        if "login.htm" in resp.url or "err=" in resp.url:
            print("   ERROR: Login failed. The router returned the login page or an error.")
            print("   Debug - Full Response URL:", resp.url)
            print("\n   Possible causes:")
            print("   1. Wrong username (is it 'admin'?)")
            print("   2. Wrong password (check PASSWORD variable)")
            print("   3. Token expired (unlikely)")
            return
        else:
            print("   Login successful!")
            print(f"   Cookies after login: {dict(session.cookies)}")
            
    except requests.RequestException as e:
        print(f"Login POST failed: {e}")
        return

    # 3. Fetch System Reboot Page (to get NEW Token/Keys)
    print("\n3. Fetching Reboot Page (system_r.htm)...")
    try:
        resp = session.get(REBOOT_PAGE_URL)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"Failed to load reboot page: {e}")
        return

    payload_b64 = extract_payload_from_html(resp.text)
    if not payload_b64:
        print("Error: Could not find auth payload in system_r page.")
        return

    sys_auth_data = decode_payload(payload_b64)
    print(f"   New Token extracted: {sys_auth_data['token']}")
    
    # 4. Send Reboot Command
    print("\n4. Sending Reboot Command...")
    
    # The command is simply "reboot" (found via browser console: subFormSYSBoot = "reboot")
    cmd = "reboot"
    
    encrypted_action = encrypt_aes(cmd, sys_auth_data['aes_key'], sys_auth_data['aes_iv'])
    
    print(f"   Debug - Command: {cmd}")
    print(f"   Debug - Encrypted Action (full): {encrypted_action}")
    print(f"   Debug - Encrypted Action Length: {len(encrypted_action)} chars")
    
    reboot_data = {
        'action': encrypted_action,
        'httoken': sys_auth_data['token'],
        'submit_button': 'index.htm'
    }
    
    # Calculate what content-length would be
    from urllib.parse import urlencode
    encoded_body = urlencode(reboot_data)
    print(f"   Debug - Full POST body: {encoded_body}")
    print(f"   Debug - Content-Length would be: {len(encoded_body)}")
    
    try:
        headers = {
            'Referer': REBOOT_PAGE_URL,
            'Origin': BASE_URL,
            'Content-Type': 'application/x-www-form-urlencoded',
        }
        resp = session.post(APPLY_CGI_URL, data=reboot_data, headers=headers)
        print(f"   Reboot Request Sent. Status: {resp.status_code}")
        print(f"   Response URL: {resp.url}")
        print(f"   Response Body (first 500 chars): {resp.text[:500]}")
        
        if resp.status_code == 200:
            print("\n   Reboot command sent! Router should restart in ~80 seconds.")
    except requests.RequestException as e:
        print(f"Reboot POST failed: {e}")

if __name__ == "__main__":
    main()
