"""Webhook para a WhatsApp Business Cloud API (Meta).

Arrancar:
    pip install -r requirements.txt
    export WHATSAPP_TOKEN=...          # token da app Meta
    export WHATSAPP_PHONE_ID=...       # ID do número de telefone do bot
    export WHATSAPP_VERIFY_TOKEN=...   # texto à tua escolha, igual ao do painel Meta
    export WHATSAPP_APP_SECRET=...     # para validar que os pedidos vêm da Meta
    uvicorn padel.whatsapp:app --port 8000

Depois configura o URL público (https://.../webhook) no painel da app Meta.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .bot import Bot
from .service import Padel

GRAPH_URL = "https://graph.facebook.com/v21.0/{phone_id}/messages"

app = FastAPI()
bot = Bot(Padel(os.environ.get("PADEL_DB", "padel.db")))


@app.get("/webhook")
def verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == os.environ["WHATSAPP_VERIFY_TOKEN"]:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403)


@app.post("/webhook")
async def receive(request: Request):
    body = await request.body()
    _check_signature(body, request.headers.get("X-Hub-Signature-256", ""))
    data = json.loads(body)
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            for msg in change.get("value", {}).get("messages", []):
                if msg.get("type") != "text":
                    continue
                for to, text in bot.handle(msg["from"], msg["text"]["body"]):
                    send_text(to, text)
    return {"ok": True}


def _check_signature(body: bytes, header: str) -> None:
    secret = os.environ["WHATSAPP_APP_SECRET"].encode()
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, header):
        raise HTTPException(401, "Assinatura inválida")


def send_text(to: str, text: str) -> None:
    """Envia texto livre. Nota: fora da janela de 24h desde a última mensagem
    do jogador, a Meta exige mensagens "template" pré-aprovadas."""
    req = urllib.request.Request(
        GRAPH_URL.format(phone_id=os.environ["WHATSAPP_PHONE_ID"]),
        data=json.dumps({"messaging_product": "whatsapp", "to": to,
                         "type": "text", "text": {"body": text}}).encode(),
        headers={"Authorization": f"Bearer {os.environ['WHATSAPP_TOKEN']}",
                 "Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=10)
