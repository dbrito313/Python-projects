"""Testa o bot no terminal, como se fosses vários jogadores no WhatsApp.

    python3 simulador_chat.py

Escreve:  <telefone>: <mensagem>     ex:  911: REGISTAR Ana M3
Já existe um clube de exemplo: admin com telefone 'admin', grupos CLUBE-M3 e CLUBE-M4.
"""
from padel.bot import Bot
from padel.service import Padel


def main():
    padel = Padel()
    club = padel.create_club("Clube Exemplo", "admin")
    padel.create_group("CLUBE-M3", club, "M3", "https://chat.whatsapp.com/exemplo-m3")
    padel.create_group("CLUBE-M4", club, "M4", "https://chat.whatsapp.com/exemplo-m4")
    bot = Bot(padel)
    print(__doc__)
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            break
        if ":" not in line:
            print("Formato: <telefone>: <mensagem>")
            continue
        phone, text = (x.strip() for x in line.split(":", 1))
        for to, msg in bot.handle(phone, text):
            print(f"  📱 para {to}:\n    " + msg.replace("\n", "\n    "))


if __name__ == "__main__":
    main()
