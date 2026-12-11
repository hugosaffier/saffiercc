# Rotina diária no pvmedserver

Todo dia útil às 9h o servidor: busca leads novos na base da Receita, publica as prévias em
`saffier.cc/p/...`, envia o lote do dia pelo hugo@saffier.cc e anota quem recebeu, para nunca repetir.
Quando alguém abre a prévia, chega um e-mail no hugo@saffier.cc.

Tudo abaixo é feito no pvmedserver, por SSH, como `administrador`.

## 0. Supabase (uma vez)

No SQL Editor do projeto, rode `supabase/002_aviso_abertura.sql` (ativa o aviso de abertura) e
`supabase/003_painel.sql` (painel de envios). Depois defina a senha do painel, numa consulta separada:

```sql
select public.painel_definir_senha('uma-senha-longa-so-sua');
```

## 1. Chave de acesso ao repositório (só leitura)

```bash
ssh-keygen -t ed25519 -f ~/.ssh/saffiercc_deploy -N "" -C "pvmedserver-saffiercc"
cat ~/.ssh/saffiercc_deploy.pub
```

Copie a linha que aparecer e cole no GitHub: repositório `saffiercc` > Settings > **Deploy keys** >
Add deploy key (título "pvmedserver", **sem** marcar "Allow write access").

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-saffiercc
  HostName github.com
  User git
  IdentityFile ~/.ssh/saffiercc_deploy
  IdentitiesOnly yes
EOF
sudo mkdir -p /srv/saffiercc && sudo chown administrador: /srv/saffiercc
git clone git@github-saffiercc:hugosaffier/saffiercc.git /srv/saffiercc
```

## 2. Python

```bash
cd /srv/saffiercc/prospeccao
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 3. Senhas e chaves (.env)

```bash
cp .env.exemplo .env
grep PG_URL /srv/prospeccao/.env      # copie essa linha para o .env novo
nano .env
chmod 600 .env
```

Preencha no `.env`:
- `PG_URL`: a mesma do importador da Receita.
- `SAFFIER_SUPABASE_SECRET`: Supabase > Project Settings > API Keys > **Secret keys** (`sb_secret_...`).
- `SAFFIER_SMTP_SENHA`: a senha da caixa hugo@saffier.cc na Hostinger.
- `LOTE_DIA=40` para começar.

Esse arquivo fica só no servidor. Não vai para o Git nem para o chat.

## 4. Ensaio (não envia nada)

```bash
.venv/bin/python rodar_dia.py --ensaio --qualquer-hora
ls saida/rascunhos/            # e-mails que seriam enviados
tail -30 logs/rodar_dia.log
```

As prévias já ficam no ar. Abra um dos links que aparecem nos rascunhos e confira.

## 5. Primeiro envio de verdade

Comece pequeno: ponha `LOTE_DIA=10` no `.env` e rode, em horário comercial:

```bash
.venv/bin/python rodar_dia.py
```

Leva um tempo: são 1 a 3 minutos entre um e-mail e outro. Confira a pasta Enviados no webmail.

## 6. Agendar (segunda a sexta, 9h)

Confira o fuso do servidor: `timedatectl | grep "Time zone"`. Se for `America/Sao_Paulo`, use `0 9`.
Se for UTC, use `0 12`.

```bash
crontab -e
```

Adicione a linha:

```
0 9 * * 1-5 cd /srv/saffiercc/prospeccao && git -C /srv/saffiercc pull -q && .venv/bin/python rodar_dia.py >> logs/cron.log 2>&1
```

Para comparar horários no relatório do painel, use três rodadas de 10 (8h, 12h e 20h de Brasília;
horários abaixo em UTC). A das 20h leva `--qualquer-hora` porque fica fora da janela 8h-18h:

```
0 11 * * 1-5 cd /srv/saffiercc/prospeccao && git -C /srv/saffiercc pull -q && .venv/bin/python rodar_dia.py --lote 10 >> logs/cron.log 2>&1
0 15 * * 1-5 cd /srv/saffiercc/prospeccao && git -C /srv/saffiercc pull -q && .venv/bin/python rodar_dia.py --lote 10 >> logs/cron.log 2>&1
0 23 * * 1-5 cd /srv/saffiercc/prospeccao && git -C /srv/saffiercc pull -q && .venv/bin/python rodar_dia.py --lote 10 --qualquer-hora >> logs/cron.log 2>&1
```

O `git pull` faz o servidor usar sempre a versão mais nova dos scripts.

## Dia a dia

- **Painel:** `https://saffier.cc/p/painel.php` mostra quem recebeu, quando e quem abriu a prévia.
  Logado no painel, as prévias que você abre não contam como abertura do cliente.

- **Alguém pediu para sair:** coloque o e-mail (ou `@dominio`) no `nao_enviar.txt` do servidor.
  Na rodada seguinte ele entra na tabela de bloqueados e nunca mais recebe.
- **Quem abriu:** chega e-mail na hora. No Supabase, a view `visitas_resumo` mostra o histórico.
- **Quem já recebeu:** tabela `prospeccao.contatados` no Postgres do servidor.
- **Aumentar o volume:** suba `LOTE_DIA` aos poucos (40, depois 80, depois até 150).
- **Outros ramos ou cidade:** `RAMOS`, `UF` e `MUNICIPIO` no `.env`.

## Base do Brasil inteiro (opcional, à noite)

```bash
df -h /srv                      # precisa de dezenas de GB livres
nano /srv/prospeccao/.env       # UFS=TODAS
cd /srv/prospeccao && nohup ./rodar_importacao.sh --forcar > /dev/null 2>&1 &
```

O painel da Provita continua funcionando durante a importação: a tabela só é trocada no final.
