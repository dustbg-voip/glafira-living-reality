# Γλαφυρά / Living Reality

AI companion platform with persistent memory, WebRTC communication, and character-based chat system.

## Architecture

sudo tee /var/backups/github_clean/README.md > /dev/null << 'EOF'
# Γλαφυρά / Living Reality

AI companion platform with persistent memory, WebRTC communication, and character-based chat system.

## Project Structure
- `server/` — Python FastAPI backends
- `web/` — Frontend interfaces
- `config/` — Nginx and TURN configuration
- `docs/` — Database documentation

## Setup
1. Copy `.env.example` to `.env`
2. Fill in API keys
3. Run servers
4. Configure nginx and TURN

## Features
- Persistent memory (ChromaDB)
- Character system with relations
- WebRTC audio/video calls
- Multi-provider AI with fallback
- Subscription tiers (guest/free/premium)

## License
MIT
