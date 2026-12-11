#!/usr/bin/env python3
"""
Rotina diária da prospecção (roda no pvmedserver, pelo cron).

  1. Busca leads novos direto no Postgres da Receita, pulando quem já foi
     contatado ou pediu para sair (tabelas prospeccao.contatados e prospeccao.bloqueados).
  2. Publica as prévias no Supabase (gerar_sites.py --publicar).
  3. Envia o lote do dia pela Hostinger (enviar.py --enviar).
  4. Grava quem recebeu em prospeccao.contatados, para nunca repetir.
  5. Publica a lista de envios no Supabase (tabela envios), para o painel saffier.cc/p/painel.php.

Uso:
  python rodar_dia.py              # rotina completa (envia de verdade)
  python rodar_dia.py --ensaio     # busca e publica, mas só gera rascunhos de e-mail
  python rodar_dia.py --qualquer-hora
  python rodar_dia.py --lote 10     # só 10 nesta rodada (ex.: 3 rodadas por dia no cron)

Configuração: arquivo .env nesta pasta (veja .env.exemplo). Nunca vai para o Git.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PASTA = Path(__file__).resolve().parent
SAIDA = PASTA / "saida"
LOGS = PASTA / "logs"

log = logging.getLogger("rodar_dia")

CNAES = {
    "estetica": ["9602501", "9602502"],
    "restaurante": ["5611201", "5611203", "5611204", "5611205"],
    "academia": ["9313100"],
    # contabilidade, consultoria contábil, consultoria empresarial, engenharia, arquitetura, seguros
    "servicos": ["6920601", "6920602", "7020400", "7112000", "7111100", "6622300"],
}
CONTABILIDADE = ["6920601", "6920602"]
EMAILS_GRATUITOS = ["gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "live.com",
                    "bol.com.br", "uol.com.br", "terra.com.br", "ig.com.br", "icloud.com", "msn.com",
                    "globo.com", "oi.com.br"]


def carregar_env():
    arq = PASTA / ".env"
    if not arq.exists():
        sys.exit(f"Falta o arquivo {arq} (copie o .env.exemplo e preencha).")
    for linha in arq.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        k, v = linha.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    for k in ("PG_URL", "SAFFIER_SUPABASE_SECRET", "SAFFIER_SMTP_SENHA"):
        if not os.getenv(k):
            sys.exit(f"Falta {k} no .env")


TABELAS = """
create table if not exists prospeccao.contatados (
  cnpj        text primary key,
  email       text,
  slug        text,
  status      text not null,            -- enviado | recusado
  enviado_em  timestamptz not null default now()
);
create index if not exists contatados_email_idx on prospeccao.contatados (email);
create table if not exists prospeccao.bloqueados (
  valor       text primary key,         -- e-mail completo ou @dominio
  criado_em   timestamptz not null default now()
);
"""

CONSULTA = """
select e.cnpj, e.razao_social, e.nome_fantasia, e.cnae_principal, e.cnae_descricao,
       e.logradouro, e.numero, e.bairro, e.municipio, e.uf, e.telefone_1, e.telefone_2,
       e.email, e.email_dominio, e.data_abertura, e.mei,
       case
         when e.cnae_principal = any(%(c_est)s) then 'estetica'
         when e.cnae_principal = any(%(c_res)s) then 'restaurante'
         when e.cnae_principal = any(%(c_aca)s) then 'academia'
         when e.cnae_principal = any(%(c_ser)s) then 'servicos'
       end as ramo,
       (e.email_dominio = any(%(gratis)s)) as email_gratuito
from prospeccao.empresas e
where e.uf = %(uf)s
  and e.municipio = %(municipio)s
  and e.cnae_principal = any(%(cnaes)s)
  and e.email is not null
  -- contato de terceiro fica de fora, exceto e-mail "de escritório contábil" quando a empresa É de contabilidade
  and (not e.contato_terceiro
       or (e.cnae_principal = any(%(c_cont)s) and e.motivo_contato_terceiro = 'E-mail de escritório'))
  and (%(incluir_mei)s or not e.mei)
  and e.data_abertura < now() - interval '2 years'
  and e.matriz_filial = 'MATRIZ'
  and not exists (select 1 from prospeccao.contatados c where c.cnpj = e.cnpj or c.email = e.email)
  and not exists (select 1 from prospeccao.bloqueados b
                  where b.valor = e.email or b.valor = '@' || e.email_dominio)
order by random()
limit %(limite)s
"""


def buscar_leads(pg, ramos: list[str], uf: str, municipio: str, limite: int, incluir_mei: bool) -> Path:
    cnaes = [c for r in ramos for c in CNAES[r]]
    cur = pg.execute(CONSULTA, {
        "c_est": CNAES["estetica"], "c_res": CNAES["restaurante"], "c_aca": CNAES["academia"],
        "c_ser": CNAES["servicos"], "c_cont": CONTABILIDADE,
        "gratis": EMAILS_GRATUITOS, "uf": uf, "municipio": municipio, "cnaes": cnaes, "limite": limite,
        "incluir_mei": incluir_mei,
    })
    colunas = [d.name for d in cur.description]
    linhas = cur.fetchall()
    SAIDA.mkdir(exist_ok=True)
    arq = SAIDA / f"leads_{datetime.now():%Y%m%d}.csv"
    with open(arq, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(colunas)
        for l in linhas:
            w.writerow(["t" if v is True else "f" if v is False else ("" if v is None else v) for v in l])
    log.info("%d leads novos selecionados (%s, %s)", len(linhas), municipio, uf)
    return arq


def sincronizar_bloqueados(pg):
    arq = PASTA / "nao_enviar.txt"
    if not arq.exists():
        return
    valores = {l.strip().lower() for l in arq.read_text(encoding="utf-8").splitlines()
               if l.strip() and not l.startswith("#")}
    for v in valores:
        pg.execute("insert into prospeccao.bloqueados (valor) values (%s) on conflict do nothing", (v,))
    if valores:
        log.info("%d bloqueios sincronizados de nao_enviar.txt", len(valores))


def gravar_contatados(pg):
    """Copia o registro local do enviar.py (saida/enviados.csv) para o banco."""
    reg = SAIDA / "enviados.csv"
    if not reg.exists():
        return 0
    n = 0
    with open(reg, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            slug = r.get("url", "").rstrip("/").rsplit("/", 1)[-1]
            pg.execute("""
                insert into prospeccao.contatados (cnpj, email, slug, status, enviado_em)
                values (%s, %s, %s, %s, %s)
                on conflict (cnpj) do update set status = excluded.status, email = excluded.email
            """, (r["cnpj"], r["email"], slug, r["status"], r["data"]))
            n += 1
    return n


def publicar_envios(pg, supabase_url: str):
    """Manda saida/enviados.csv para a tabela envios do Supabase (alimenta o painel).

    Reenvia o registro inteiro a cada rodada (upsert por CNPJ), então também cobre
    envios antigos e rodadas em que esta etapa falhou. Erro aqui não interrompe a rotina.
    """
    reg = SAIDA / "enviados.csv"
    if not reg.exists():
        return
    por_cnpj = {}
    with open(reg, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            atual = por_cnpj.get(r["cnpj"])
            # Se o mesmo CNPJ aparece mais de uma vez, vale o envio bem-sucedido.
            if atual and atual["status"] == "enviado" and r["status"] != "enviado":
                continue
            por_cnpj[r["cnpj"]] = {
                "cnpj": r["cnpj"],
                "email": r["email"],
                "slug": r.get("url", "").rstrip("/").rsplit("/", 1)[-1] or None,
                "status": r["status"],
                "enviado_em": datetime.fromisoformat(r["data"]).astimezone().isoformat(),
                "atualizado_em": datetime.now().astimezone().isoformat(),
            }
    linhas = list(por_cnpj.values())
    if not linhas:
        return
    # Dados para as métricas do painel (MEI, ramo, e-mail gratuito), direto da base da Receita.
    ramo_do_cnae = {c: r for r, cs in CNAES.items() for c in cs}
    detalhes = {}
    try:
        cur = pg.execute("select cnpj, mei, cnae_principal, email_dominio from prospeccao.empresas "
                         "where cnpj = any(%s)", (list(por_cnpj),))
        for cnpj, mei, cnae, dominio in cur.fetchall():
            detalhes[cnpj] = {"mei": mei, "ramo": ramo_do_cnae.get(cnae),
                              "email_gratuito": (dominio or "").lower() in EMAILS_GRATUITOS}
    except Exception as e:
        log.error("Painel: não consegui ler MEI/ramo da base: %s", e)
    for l in linhas:
        l.update(detalhes.get(l["cnpj"], {"mei": None, "ramo": None, "email_gratuito": None}))
    chave = os.environ["SAFFIER_SUPABASE_SECRET"].strip()
    cab = {"apikey": chave, "Content-Type": "application/json",
           "Prefer": "resolution=merge-duplicates,return=minimal"}
    if chave.startswith("eyJ"):
        cab["Authorization"] = f"Bearer {chave}"
    url = supabase_url.rstrip("/") + "/rest/v1/envios?on_conflict=cnpj"
    try:
        for i in range(0, len(linhas), 500):
            req = urllib.request.Request(url, data=json.dumps(linhas[i:i + 500]).encode(),
                                         method="POST", headers=cab)
            urllib.request.urlopen(req, timeout=60).read()
        log.info("Painel: %d envios publicados no Supabase", len(linhas))
    except urllib.error.HTTPError as e:
        log.error("Painel: erro do Supabase (%s): %s", e.code, e.read().decode()[:300])
    except Exception as e:  # rede fora do ar etc.: tenta de novo na próxima rodada
        log.error("Painel: falha ao publicar envios: %s", e)


def rodar(cmd: list[str]) -> int:
    log.info("$ %s", " ".join(cmd))
    p = subprocess.run(cmd, cwd=PASTA, capture_output=True, text=True)
    for linha in (p.stdout + p.stderr).splitlines():
        log.info("  %s", linha)
    return p.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ensaio", action="store_true", help="publica as prévias mas não envia e-mail")
    ap.add_argument("--qualquer-hora", action="store_true")
    ap.add_argument("--lote", type=int, default=0,
                    help="e-mails nesta rodada (padrão: LOTE_DIA do .env); útil com várias rodadas por dia")
    a = ap.parse_args()

    LOGS.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.FileHandler(LOGS / "rodar_dia.log", encoding="utf-8"),
                                  logging.StreamHandler()])
    carregar_env()
    sys.path.insert(0, str(PASTA))
    import config
    import psycopg

    ramos = [r.strip() for r in os.getenv("RAMOS", "estetica,restaurante,academia,servicos").split(",") if r.strip()]
    uf = os.getenv("UF", "RJ")
    municipio = os.getenv("MUNICIPIO", "RIO DE JANEIRO")
    lote = a.lote or int(os.getenv("LOTE_DIA", str(config.LIMITE_POR_DIA)))
    # MEI sem nome fantasia é descartado pelo gerador (a razão social é o nome da pessoa + CPF).
    incluir_mei = os.getenv("INCLUIR_MEI", "sim").lower() in ("sim", "1", "true")

    with psycopg.connect(os.environ["PG_URL"], autocommit=True) as pg:
        pg.execute(TABELAS)
        sincronizar_bloqueados(pg)
        # O registro local pode ter envios de rodadas anteriores: grava antes de selecionar.
        gravar_contatados(pg)
        # Pega o triplo do lote: parte cai por e-mail inválido ou domínio sem servidor.
        leads = buscar_leads(pg, ramos, uf, municipio, lote * 3, incluir_mei)

        if rodar([sys.executable, "gerar_sites.py", str(leads), "--publicar"]) != 0:
            sys.exit("Falha ao publicar as prévias (veja o log).")

        cmd = [sys.executable, "enviar.py", "--limite", str(lote)]
        if not a.ensaio:
            cmd.append("--enviar")
        if a.qualquer_hora:
            cmd.append("--qualquer-hora")
        rodar(cmd)

        n = gravar_contatados(pg)
        log.info("Contatados registrados no banco: %d no total do registro local", n)

        publicar_envios(pg, config.SUPABASE_URL)


if __name__ == "__main__":
    main()
