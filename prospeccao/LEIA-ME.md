# Prospecção de sites: Saffier

> **Rotina automática:** no pvmedserver, o `rodar_dia.py` faz tudo sozinho todo dia útil.
> Instalação em `INSTALAR-PVMEDSERVER.md`. O passo a passo abaixo é para rodar à mão.

Gera uma prévia de site para cada empresa da base da Receita, publica em
`https://saffier.cc/p/<slug>` e manda um único e-mail pessoal, do hugo@saffier.cc, com o link.
Custo por site: zero (template + dados da Receita, sem IA). Nada de subir arquivo por empresa:
cada prévia é uma linha no Supabase.

## Uma vez só

1. `pip install dnspython`
2. **config.py:** preencha `HUGO_WHATSAPP` e `HUGO_TELEFONE_ASSINATURA`.
3. **Chave secreta do Supabase** (Project Settings > API Keys > Secret keys, começa com `sb_secret_`).
   Ela é usada só aqui, no seu computador, para gravar as prévias. Nunca coloque em arquivo nem no Git.
   No Windows (PowerShell), para a sessão atual:
   `$env:SAFFIER_SUPABASE_SECRET="sb_secret_..."`. Se não definir, o script pergunta.
4. **Hostinger:** confira o plano de e-mail (Business Starter = 1000 envios/dia por caixa) e o DKIM do saffier.cc.

## Todo dia de envio

1. **Leads:** no pvmedserver, rode `selecionar_leads.sql` e exporte para `leads.csv`.
2. **Conferir (opcional):** `python gerar_sites.py leads.csv --conferir --limite 10`
   gera HTML em `saida/conferir/` para você abrir, sem publicar nada.
3. **Publicar:** `python gerar_sites.py leads.csv --publicar --limite 40`
   Grava no Supabase e as prévias já ficam no ar. Gera `saida/fila_envio.csv`.
4. **Ensaiar os e-mails:** `python enviar.py` (só gera rascunhos em `saida/rascunhos/`).
5. **Enviar:** `python enviar.py --enviar` (pergunta a senha do e-mail).

## Quem abriu a prévia

No Supabase, Table Editor > `visitas_resumo`: aberturas, primeira e última vez de cada empresa.
Quem abriu é a hora de ligar.

## Regras que o envio segue sozinho

- Nunca escreve duas vezes para o mesmo CNPJ ou e-mail (`saida/enviados.csv`). Não apague esse arquivo.
- Pula quem está em `nao_enviar.txt`. Quem pedir para sair entra lá.
- Pula domínio sem servidor de e-mail e prévia que não abre.
- Até 40 por dia, com 1 a 3 minutos entre envios, de segunda a sexta, das 8h às 18h.

## Ajustes

- Textos do e-mail: começo do `enviar.py`
- Serviços, títulos, cores e fotos por ramo: começo do `gerar_sites.py`
- Layout: `../p/templates/` (um push em `p/` publica a mudança para todas as prévias)
- Tirar uma prévia do ar: no Supabase, mude `ativo` para false na tabela `previas`
