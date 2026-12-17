# Padel Níveis — jogos equilibrados via WhatsApp

Um bot de WhatsApp para clubes de padel em que **quem entra num grupo M3 só
joga jogos M3**, e em que nem o jogador ("sou M3, juro") nem o clube ("mete-o
lá, que é para encher o campo") conseguem fazer batota com o nível.

## A ideia central

> O nível não é declarado: é **medido** pelos resultados, e pertence ao
> **jogador**, não ao clube.

| Problema | Como é resolvido |
|---|---|
| "Falso M3" com ego | Entra como *provisório* com incerteza alta. Cada resultado mexe muito no rating dele. Se não é M3, cai para fora da banda e o bot deixa de o aceitar nos jogos M3. |
| Um provisório estraga jogos | No máximo **1 provisório por jogo**, e as equipas são sempre equilibradas (o mais forte joga com o mais fraco). |
| Clube mete quem quer no grupo | O grupo de WhatsApp é só para conversar. **A inscrição nos jogos é feita ao bot, pelo próprio jogador, a partir do número dele**, e o bot só aceita quem tem rating dentro da banda do grupo. O clube não consegue inscrever ninguém nem editar ratings. |
| Clube "recomenda" níveis inflacionados | As recomendações são verificadas mais tarde pelos resultados. Um clube cujas recomendações falham perde a confiança e as recomendações dele deixam de ter efeito. |
| Resultados inventados | Só contam quando um **adversário confirma** (ou ao fim de 24h sem contestação). |
| Mudar de nível à mão | Depois do primeiro jogo, o nível já não se pode alterar. |
| Um mau dia expulsa alguém | Só sai do grupo quem está fora do nível **com confiança** (ver "Compromisso" abaixo). |

### Como o rating funciona (`padel/rating.py`)

Baseia-se no Glicko (uma versão do Elo com incerteza), adaptado a pares:

- Cada jogador tem `mu` (força) e `rd` (incerteza). M3 = 1500–1700.
- Conta os **jogos ganhos**, não só a vitória: um 6-1 6-2 diz muito mais
  sobre o nível do que um 7-6 6-7 10-8.
- Em pares, cada jogador só pesa metade na equipa; a fórmula tem isso em conta.
- Jogadores novos (incerteza alta) mexem muito; veteranos mexem pouco, por
  isso perder contra um falso M3 quase não estraga o rating dos outros.
- Parado muito tempo, a incerteza volta a subir.

## Simulação

`python3 simulacao.py` cria um grupo M3 com 12 veteranos, 1 novato honesto
(é mesmo M3) e 1 "falso M3" que joga como um M5, e simula 40 dias de jogos:

```
=== 40 simulações de 40 dias ===
Jogos M3 que o falso M3 conseguiu jogar: mediana 11, pior caso 40
Novato honesto manteve-se no M3: 38/40
Veteranos M3 expulsos injustamente: 0 em 480
```

### Compromisso: rapidez vs. justiça

Há um compromisso real entre apanhar o falso M3 depressa e não expulsar um
M3 verdadeiro que teve uma má semana. O ponto atual privilegia **não expulsar
honestos**. Isto afina-se em `padel/levels.py` (`TOLERANCE`, `BENEFIT_OF_DOUBT`).
Tolerâncias mais baixas apanham o falso M3 mais depressa, mas aumentam os falsos alarmes.

A simulação é pessimista: como as equipas são equilibradas, o falso M3 joga
sempre com o melhor parceiro, o que esconde o nível dele. Na vida real a
diferença entre um M5 e um M3 nota-se muito mais do que num modelo estatístico.

## Experimentar sem WhatsApp

```bash
python3 simulador_chat.py
> 911: REGISTAR Ana M3
> 911: ENTRAR CLUBE-M3
> admin: NOVOJOGO CLUBE-M3 2026-12-20 19:00 Campo 1
> 911: JOGAR 1
```

Testes: `python3 -m unittest`

## Ligar ao WhatsApp

`padel/whatsapp.py` é um webhook para a **WhatsApp Business Cloud API** (oficial, da Meta).

```bash
pip install -r requirements.txt
export WHATSAPP_TOKEN=... WHATSAPP_PHONE_ID=... WHATSAPP_VERIFY_TOKEN=... WHATSAPP_APP_SECRET=...
uvicorn padel.whatsapp:app --port 8000
```

**Limitações a saber antes de avançar:**

1. **Grupos.** A API oficial foi feita para conversas 1-para-1. O suporte a
   grupos é limitado e recente; confirma na documentação atual da Meta o que
   está disponível para o teu tipo de conta. Por isso o desenho **não depende
   de o bot controlar o grupo**: o bot controla as *inscrições nos jogos*. Quando
   alguém deixa de ser do nível, o bot avisa o admin para o tirar do grupo.
2. **Bibliotecas não oficiais** (Baileys, whatsapp-web.js) controlam grupos,
   mas violam os termos do WhatsApp e o número pode ser banido. Não recomendo.
3. **Janela de 24h.** Só podes enviar texto livre a quem te escreveu nas
   últimas 24h. Fora disso (ex.: "o teu jogo fechou"), a Meta exige mensagens
   *template* pré-aprovadas.
4. **Custos.** A Meta cobra por conversa iniciada pelo negócio.

## Comandos

| Jogador | |
|---|---|
| `REGISTAR <nome> <nível>` | ex: `REGISTAR Ana M3` |
| `NIVEL` | ver rating, incerteza e nível |
| `ENTRAR <grupo>` | pedir entrada (só se o nível bater) |
| `JOGOS` / `JOGAR <id>` / `SAIR <id>` | jogos abertos nos teus grupos |
| `RESULTADO <id> 6-4 6-3` | os teus jogos primeiro |
| `CONFIRMAR <id>` / `CONTESTAR <id>` | só adversários |

| Admin do clube | |
|---|---|
| `NOVOJOGO <grupo> <AAAA-MM-DD> <HH:MM> [campo]` | abre um jogo |
| `RECOMENDAR <telefone> <nível>` | só para jogadores sem jogos; é verificado depois |

## Estrutura

```
padel/rating.py       modelo de rating (Glicko adaptado a pares e a jogos ganhos)
padel/levels.py       bandas M1–M6 e regras de entrada/saída de grupos
padel/matchmaking.py  equipas equilibradas
padel/service.py      regras de negócio + base de dados SQLite
padel/bot.py          interpreta mensagens -> respostas
padel/whatsapp.py     webhook da WhatsApp Cloud API
simulacao.py          prova de que o falso M3 é apanhado
simulador_chat.py     testar o bot no terminal
```

## Próximos passos sugeridos

- Painel web para os clubes (jogos, campos, histórico) e para cada jogador.
- *Templates* da Meta para notificações fora da janela de 24h.
- Tarefa periódica a correr `auto_confirm` (ex.: a cada hora).
- Calibrar as bandas M1–M6 com dados reais de um clube piloto.
- "Sinalizar nível" entre jogadores, como sinal extra (com cuidado para não ser usado para perseguir alguém).
- Verificação de identidade simples (1 pessoa = 1 número) para impedir contas duplicadas.
