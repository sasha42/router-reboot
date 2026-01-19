# Router Reboot Script

Automated script to login and reboot an Arcadyan-based router (commonly used by ISPs like SFR, Vodafone, etc.) via its web interface.

---

## Quick Start

### 1. Install Python Dependencies

```bash
# Create virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install required packages
pip install requests pycryptodome
```

### 2. Configure Credentials

Edit `reboot.py` and set your router credentials:

```python
ROUTER_IP = '192.168.1.1'     # Your router's IP
USERNAME = 'admin'            # Your username
PASSWORD = 'your_password'    # Your password (will be truncated to 16 chars)
```

### 3. Run Manually

```bash
python reboot.py
```

---

## Scheduling with Systemd (Linux)

To run the script automatically every day at 3:00 AM, use a systemd timer. This is the standard method for Linux servers (Raspberry Pi, Ubuntu, Debian, etc.).

### 1. Edit the Service Files

Two template files are included in this repo:
- `router-reboot.service`: Defines **what** to run.
- `router-reboot.timer`: Defines **when** to run it.

Open `router-reboot.service` and update the paths and user:

```ini
[Service]
User=your_linux_username
WorkingDirectory=/home/your_user/REBOOT_ROUTER
ExecStart=/home/your_user/REBOOT_ROUTER/venv/bin/python reboot.py
```

### 2. Install the Units

Copy the files to the systemd directory:

```bash
sudo cp router-reboot.service /etc/systemd/system/
sudo cp router-reboot.timer /etc/systemd/system/
```

### 3. Enable and Start the Timer

```bash
# Reload systemd to recognize the new files
sudo systemctl daemon-reload

# Enable the timer to start on boot
sudo systemctl enable router-reboot.timer

# Start the timer immediately
sudo systemctl start router-reboot.timer
```

### 4. Verify Status

Check that the timer is active and waiting for the next run:

```bash
sudo systemctl list-timers router-reboot.timer
```

To see logs from previous runs:

```bash
sudo journalctl -u router-reboot.service
```

---

## Technical Specification

This section documents the reverse-engineered authentication and command protocol used by Arcadyan router firmware.

### Overview

The router uses a multi-layer security scheme:
1. **Password Hashing**: SHA512(MD5(password))
2. **Session Tokens**: Extracted from a hidden image element
3. **Command Encryption**: AES-256-CBC with keys embedded in page HTML
4. **CSRF Protection**: `httoken` must accompany all requests

### Authentication Flow

```
┌─────────────┐     GET /login.htm      ┌─────────────┐
│   Client    │ ──────────────────────► │   Router    │
│             │ ◄────────────────────── │             │
│             │   HTML with hidden GIF  │             │
│             │                         │             │
│  Extract:   │                         │             │
│  - AES Key  │                         │             │
│  - AES IV   │                         │             │
│  - httoken  │                         │             │
│             │                         │             │
│  Hash:      │     POST /login.cgi     │             │
│  - username │ ──────────────────────► │             │
│  - password │   usr, pws, httoken     │             │
│             │ ◄────────────────────── │             │
│             │   Set-Cookie: SID=...   │             │
└─────────────┘                         └─────────────┘
```

### Step 1: Token Extraction

Each page contains a hidden 1x1 transparent GIF with embedded data:

```html
<img title="spacer" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7[PAYLOAD]">
```

The base64 string consists of:
- **Bytes 0-55**: Standard 1x1 transparent GIF header (ends with `RAA7` in base64)
- **Bytes 56+**: Custom payload containing security tokens

The payload decodes to:
| Offset | Length | Content |
|--------|--------|---------|
| 0-31   | 32 bytes | AES-256 Key (ASCII) |
| 32-47  | 16 bytes | AES IV (ASCII) |
| 48+    | Variable | Session Token (`httoken`) |

### Step 2: Password Hashing

The router uses a double-hash scheme:

```python
def hash_password(password):
    # Step 1: MD5 hash, output as lowercase hex string
    md5_hex = hashlib.md5(password.encode('utf-8')).hexdigest()
    
    # Step 2: SHA512 of the hex string (not raw bytes!)
    sha512_hex = hashlib.sha512(md5_hex.encode('utf-8')).hexdigest()
    
    return sha512_hex
```

**Important**: The login form has `maxLength="16"` on both username and password fields. The browser silently truncates input, so the script must do the same before hashing.

### Step 3: Login Request

```http
POST /login.cgi HTTP/1.1
Content-Type: application/x-www-form-urlencoded
Cookie: popup=1
Origin: http://192.168.1.1
Referer: http://192.168.1.1/login.htm

usr=[SHA512(MD5(username))]&pws=[SHA512(MD5(password))]&httoken=[token]
```

On success:
- Response redirects to `/index.htm`
- `SID` cookie is set (session identifier)

On failure:
- Response redirects to `/login.htm?err=1`

### Step 4: Command Encryption

After login, navigate to the target page (e.g., `/system_r.htm`) to get fresh tokens, then encrypt the command:

**Encryption Algorithm**: AES-256-CBC with Zero Padding

```python
def encrypt_command(cmd, key, iv):
    # Zero-pad to 16-byte boundary
    pad_len = (16 - len(cmd) % 16) % 16
    padded = cmd.encode('utf-8') + b'\x00' * pad_len
    
    # Encrypt
    cipher = AES.new(key, AES.MODE_CBC, iv)
    encrypted = cipher.encrypt(padded)
    
    # Format as percent-encoded lowercase hex
    return ''.join(f'%{b:02x}' for b in encrypted)
```

**Example** for command `"reboot"` (6 bytes → padded to 16 bytes):
```
Plaintext:  72 65 62 6f 6f 74 00 00 00 00 00 00 00 00 00 00
            r  e  b  o  o  t  [--------- zero padding --------]
Encrypted:  fe 59 3b 53 b7 57 3d ce 6e 02 3e da 1c a8 d0 5f  (example)
Formatted:  %fe%59%3b%53%b7%57%3d%ce%6e%02%3e%da%1c%a8%d0%5f
```

### Step 5: Reboot Request

```http
POST /apply_abstract.cgi HTTP/1.1
Content-Type: application/x-www-form-urlencoded
Cookie: SID=[session_id]; popup=1
Origin: http://192.168.1.1
Referer: http://192.168.1.1/system_r.htm

action=[encrypted_command]&httoken=[token]&submit_button=index.htm
```

The `action` parameter will be double-URL-encoded by the HTTP client (the `%` signs become `%25`), which is expected by the router.

### Known Command Values

| Command String | Purpose |
|---------------|---------|
| `reboot` | Restart the router |

### Session Management

- **`popup=1` cookie**: Must be set; indicates JavaScript is enabled
- **`SID` cookie**: Session identifier, set after successful login
- **`httoken`**: CSRF token, changes on each page load
- **AES Key/IV**: Changes on each page load, must be extracted fresh

---

## Files

| File | Description |
|------|-------------|
| `reboot.py` | Main single-run reboot script |
| `router-reboot.service` | Systemd service definition |
| `router-reboot.timer` | Systemd timer definition (schedule) |
| `sample_pages/` | Captured HTML pages for reference |
reb