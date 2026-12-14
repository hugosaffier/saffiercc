#!/usr/bin/env python3
"""
Envia um e-mail pessoal, em texto simples, para cada empresa da fila, pela sua caixa
da Hostinger. Cada envio também é salvo na pasta Enviados, então tudo aparece no seu
webmail como se você tivesse escrito à mão.

Por padrão NÃO envia nada: só gera os rascunhos em saida/rascunhos/ para você conferir.

Uso:
  python enviar.py                 # ensaio: gera rascunhos .eml, não envia
  python enviar.py --enviar        # envia de verdade (respeita LIMITE_POR_DIA)
  python enviar.py --enviar --limite 10

Regras de segurança:
  - Nunca manda duas vezes para o mesmo CNPJ ou e-mail (registro em saida/enviados.csv).
  - Pula quem está em nao_enviar.txt (um e-mail ou @dominio por linha).
  - Pula domínio sem servidor de e-mail (MX) e prévia que não abre.
  - Só envia de segunda a sexta, das 8h às 18h (use --qualquer-hora para ignorar).
  - Para sozinho após 3 erros seguidos do servidor.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import imaplib
import os
import random
import re
import smtplib
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

import config

PASTA = Path(__file__).resolve().parent
SAIDA = PASTA / "saida"
FILA = SAIDA / "fila_envio.csv"
REGISTRO = SAIDA / "enviados.csv"
BLOQUEIO = PASTA / "nao_enviar.txt"
RASCUNHOS = SAIDA / "rascunhos"

try:
    import dns.resolver  # pip install dnspython
except ImportError:
    dns = None

# ------------------------------------------------------------------ textos
ASSINATURA = "Abraço,\nHugo, saffier.cc"

# Linha de preço: só para MEI (para empresas maiores, R$ 490 ancoraria barato demais).
PRECO_MEI = "Para MEI, o site completo sai a partir de R$ 490."

SEM_SITE = """Oi, tudo bem?

Sou o Hugo, da Saffier, um estúdio de sites aqui no Rio. Não encontrei um site de {nome}, então montei um modelo com o nome, os serviços e o endereço de vocês:

{url}

Não precisa pagar nada para ver. Se gostar, é só responder este e-mail ou me chamar no WhatsApp {whats} que a gente ajusta com as fotos de vocês e coloca no ar em poucos dias.{preco}

Se não for o momento, sem problema. Este é o único e-mail que vou mandar.

{assinatura}
"""

COM_SITE = """Oi, tudo bem?

Sou o Hugo, da Saffier, um estúdio de sites aqui no Rio. Montei uma versão nova da página de {nome}, pensada para abrir bem no celular e levar o cliente direto para o WhatsApp de vocês:

{url}

É só uma ideia, sem compromisso. Se fizer sentido, me responde aqui ou me chama no WhatsApp {whats}.{preco}

Se não for o momento, sem problema. Este é o único e-mail que vou mandar.

{assinatura}
"""

ASSUNTO_SEM_SITE = "Eu criei um site para sua empresa"
ASSUNTO_COM_SITE = "Eu criei um site novo pra sua empresa"

# MEI cujo "nome da empresa" é o nome do próprio dono: fala com a pessoa, sem citar o nome.
PESSOA = """Oi, tudo bem?

Sou o Hugo, da Saffier, um estúdio de sites aqui no Rio. Vi que você tem um negócio de {ramo_txt}{bairro_txt} e criei um modelo de site para ele, com os serviços e o endereço:

{url}

Não precisa pagar nada para ver. Se gostar, é só responder este e-mail ou me chamar no WhatsApp {whats} que a gente ajusta com as suas fotos e coloca no ar em poucos dias.{preco}

Se não for o momento, sem problema. Este é o único e-mail que vou mandar.

{assinatura}
"""

ASSUNTO_PESSOA = "Eu criei um site para seu negócio"
RAMO_TXT = {"estetica": "beleza", "restaurante": "alimentação", "academia": "academia"}


# ------------------------------------------------------------------ apoio
def ler_registro() -> list[dict]:
    if not REGISTRO.exists():
        return []
    with open(REGISTRO, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def registrar(linha: dict):
    novo = not REGISTRO.exists()
    with open(REGISTRO, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["data", "cnpj", "email", "nome", "url", "status"])
        if novo:
            w.writeheader()
        w.writerow(linha)


def ler_bloqueio() -> set[str]:
    if not BLOQUEIO.exists():
        return set()
    return {l.strip().lower() for l in BLOQUEIO.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")}


def tem_mx(dominio: str) -> bool:
    if dns is None:
        return True
    try:
        return bool(dns.resolver.resolve(dominio, "MX", lifetime=8))
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return False
    except Exception:
        return True  # falha de rede/DNS: não dá para afirmar, deixa passar


def previa_abre(url: str) -> bool:
    try:
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "saffier-check-bot"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except Exception:
        return False


def horario_comercial() -> bool:
    # Hora de Brasília, mesmo com o servidor em UTC.
    from zoneinfo import ZoneInfo
    agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    return agora.weekday() < 5 and 8 <= agora.hour < 18


def montar_email(lead: dict) -> EmailMessage:
    sim = ("t", "true", "1", "sim")
    sem_site = str(lead.get("email_gratuito", "")).lower() in sim
    eh_mei = str(lead.get("mei", "")).lower() in sim
    whats = config.HUGO_TELEFONE_ASSINATURA or "(21) 98895-0800"
    preco = (" " + PRECO_MEI) if eh_mei else ""
    if str(lead.get("nome_pessoa", "")).lower() in sim:
        bairro = (lead.get("bairro") or "").strip()
        corpo = PESSOA.format(
            ramo_txt=RAMO_TXT.get(lead.get("ramo", ""), "serviços"),
            bairro_txt=f" em {bairro}" if bairro else "",
            url=lead["url"], whats=whats, preco=preco, assinatura=ASSINATURA)
        assunto = ASSUNTO_PESSOA
    else:
        corpo = (SEM_SITE if sem_site else COM_SITE).format(
            nome=lead["nome"], url=lead["url"], whats=whats, preco=preco, assinatura=ASSINATURA)
        assunto = (ASSUNTO_SEM_SITE if sem_site else ASSUNTO_COM_SITE).format(nome=lead["nome"])

    msg = EmailMessage()
    msg["From"] = formataddr((config.REMETENTE_NOME, config.REMETENTE_EMAIL))
    msg["To"] = lead["email"]
    msg["Subject"] = assunto
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=config.REMETENTE_EMAIL.split("@")[1])
    msg["List-Unsubscribe"] = f"<mailto:{config.REMETENTE_EMAIL}?subject=descadastrar>"
    msg.set_content(corpo)
    return msg


def pasta_enviados(imap: imaplib.IMAP4_SSL) -> str:
    typ, pastas = imap.list()
    for p in pastas or []:
        linha = p.decode(errors="ignore")
        if "\\Sent" in linha:
            return linha.split(' "')[-1].strip('" ').split(" ")[-1].strip('"')
    return "INBOX.Sent"


# ------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--enviar", action="store_true", help="envia de verdade (sem isso, só gera rascunhos)")
    ap.add_argument("--limite", type=int, default=0, help="máximo nesta rodada")
    ap.add_argument("--qualquer-hora", action="store_true")
    ap.add_argument("--sem-mx", action="store_true", help="não checa o servidor de e-mail do destinatário")
    a = ap.parse_args()

    if not FILA.exists():
        sys.exit("Rode o gerar_sites.py primeiro (não achei saida/fila_envio.csv).")

    registro = ler_registro()
    ja_cnpj = {r["cnpj"] for r in registro if r["status"] == "enviado"}
    ja_email = {r["email"] for r in registro if r["status"] == "enviado"}
    limite_24h = datetime.now() - timedelta(hours=24)
    enviados_24h = sum(1 for r in registro if r["status"] == "enviado"
                       and datetime.fromisoformat(r["data"]) > limite_24h)
    vagas = max(0, config.LIMITE_POR_DIA - enviados_24h)
    if a.limite:
        vagas = min(vagas, a.limite)
    bloqueio = ler_bloqueio()

    if a.enviar and not a.qualquer_hora and not horario_comercial():
        sys.exit("Fora do horário comercial (seg-sex, 8h-18h). Use --qualquer-hora se quiser mesmo.")
    if a.enviar and vagas == 0:
        sys.exit(f"Limite de {config.LIMITE_POR_DIA} envios nas últimas 24h já atingido.")
    if dns is None:
        print("Aviso: dnspython não instalado, pulando a checagem de MX (pip install dnspython).")

    with open(FILA, newline="", encoding="utf-8") as f:
        fila = list(csv.DictReader(f))

    # A Hostinger derruba conexões paradas em menos de 1 minuto, e entre um e-mail e outro
    # esperamos 1 a 3 minutos: por isso cada e-mail abre a sua própria conexão SMTP.
    senha = ctx = None
    imap = None
    sent_box = None

    def abrir_imap():
        nonlocal imap, sent_box
        try:
            imap = imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORTA, ssl_context=ctx)
            imap.login(config.REMETENTE_EMAIL, senha)
            sent_box = sent_box or pasta_enviados(imap)
        except Exception as e:
            print(f"Aviso: não consegui abrir o IMAP ({e}); o e-mail sai, mas sem cópia em Enviados.")
            imap = None

    def copiar_para_enviados(msg):
        nonlocal imap
        for _ in range(2):  # se a conexão caiu na pausa, reconecta uma vez
            if imap is None:
                abrir_imap()
            if imap is None:
                return
            try:
                imap.append(sent_box, "\\Seen", imaplib.Time2Internaldate(time.time()), bytes(msg))
                return
            except Exception:
                try:
                    imap.logout()
                except Exception:
                    pass
                imap = None

    if a.enviar:
        senha = os.getenv("SAFFIER_SMTP_SENHA") or getpass.getpass(f"Senha de {config.REMETENTE_EMAIL}: ")
        ctx = ssl.create_default_context()
        # Confere login antes de começar, para falhar logo se a senha estiver errada.
        with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORTA, context=ctx, timeout=60) as s:
            s.login(config.REMETENTE_EMAIL, senha)
        abrir_imap()
    else:
        RASCUNHOS.mkdir(parents=True, exist_ok=True)
        vagas = a.limite or len(fila)

    feitos = erros_seguidos = 0
    vistos: set[str] = set()
    for lead in fila:
        if feitos >= vagas:
            break
        email = lead["email"].strip().lower()
        dominio = email.split("@")[-1]
        motivo = None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", email):
            motivo = "e-mail inválido"
        elif lead["cnpj"] in ja_cnpj or email in ja_email or email in vistos:
            motivo = "já recebeu"
        elif email in bloqueio or f"@{dominio}" in bloqueio:
            motivo = "na lista nao_enviar"
        elif not a.sem_mx and not tem_mx(dominio):
            motivo = "domínio sem servidor de e-mail"
        elif a.enviar and not previa_abre(lead["url"]):
            motivo = "prévia não abre (publicou com --publicar?)"
        if motivo:
            print(f"  pulando {lead['nome']}: {motivo}")
            continue
        vistos.add(email)

        msg = montar_email(lead)
        if not a.enviar:
            nome_arq = re.sub(r"[^a-z0-9]+", "-", lead["nome"].lower()).strip("-") or lead["cnpj"]
            (RASCUNHOS / f"{nome_arq}.eml").write_bytes(bytes(msg))
            feitos += 1
            continue

        try:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORTA, context=ctx, timeout=60) as smtp:
                smtp.login(config.REMETENTE_EMAIL, senha)
                smtp.send_message(msg)
            copiar_para_enviados(msg)
            registrar({"data": datetime.now().isoformat(timespec="seconds"), "cnpj": lead["cnpj"],
                       "email": email, "nome": lead["nome"], "url": lead["url"], "status": "enviado"})
            feitos += 1
            erros_seguidos = 0
            print(f"[{feitos}/{vagas}] enviado para {lead['nome']} <{email}>")
        except smtplib.SMTPRecipientsRefused:
            registrar({"data": datetime.now().isoformat(timespec="seconds"), "cnpj": lead["cnpj"],
                       "email": email, "nome": lead["nome"], "url": lead["url"], "status": "recusado"})
            print(f"  recusado: {email}")
        except (smtplib.SMTPException, OSError) as e:
            erros_seguidos += 1
            print(f"  erro do servidor ({e}); tentativa {erros_seguidos}/3")
            if erros_seguidos >= 3:
                print("Parando: 3 erros seguidos. Confira o limite da caixa no hPanel.")
                break
        if feitos < vagas:
            time.sleep(random.uniform(config.PAUSA_MIN_SEG, config.PAUSA_MAX_SEG))

    if imap:
        try:
            imap.logout()
        except Exception:
            pass
    if a.enviar:
        print(f"Pronto: {feitos} e-mails enviados. Registro em {REGISTRO}")
    else:
        print(f"Ensaio: {feitos} rascunhos em {RASCUNHOS}. Confira e rode com --enviar.")


if __name__ == "__main__":
    main()
