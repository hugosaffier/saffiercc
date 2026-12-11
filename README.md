# saffier.cc: prévias de site

Prévias de site personalizadas para prospecção, servidas em `https://saffier.cc/p/<slug>`.

```
p/                     -> publicado em public_html/p/ (só esta pasta vai para o servidor)
  index.php            -> página única: busca a prévia no Supabase e aplica o template
  .htaccess            -> /p/<slug> vira index.php?s=<slug>
  templates/           -> estetica, restaurante, academia + custom/<slug> (páginas feitas à mão)
  img/<slug>/          -> fotos das páginas feitas à mão
prospeccao/            -> scripts locais: seleção de leads, geração e envio de e-mails
supabase/              -> SQL das tabelas (rodar no SQL Editor)
.github/workflows/     -> deploy automático por SSH (rsync) a cada push em p/
```

## Uma vez só

1. **Supabase:** cole `supabase/001_previas.sql` e depois `supabase/002_aviso_abertura.sql` no SQL Editor e rode.
2. **Segredos do GitHub** (Settings > Secrets and variables > Actions):
   `SUPABASE_URL`, `SUPABASE_KEY` (a `sb_publishable_...`), `SSH_HOST`, `SSH_PORT` (65002),
   `SSH_USER`, `SSH_PASSWORD` e `SSH_DIR` (ex.: `domains/saffier.cc/public_html/p/`, terminando em `/p/`).
   Os dados de SSH ficam em hPanel > Avançado > Acesso SSH.
3. Push em `main` mexendo em `p/` publica sozinho. Também dá para rodar à mão em Actions > "Publicar prévias" > Run workflow.

## Dia a dia

- Rotina automática no pvmedserver: `prospeccao/INSTALAR-PVMEDSERVER.md`
- Rodar à mão: `prospeccao/LEIA-ME.md`
- Aviso de abertura: na primeira vez que uma pessoa abre a prévia, chega e-mail no hugo@saffier.cc.

## Como funciona

- Cada prévia é uma linha na tabela `previas` (slug, template, dados em JSON). Mudou o template, todas mudam.
- A chave pública só consegue chamar duas funções: `get_previa` (lê uma prévia pelo slug) e
  `registrar_visita` (grava uma abertura). Não lista, não altera e não apaga nada.
- A view `visitas_resumo` mostra quem abriu a prévia e quando. Pré-visualização de link do WhatsApp conta como robô e fica de fora.
- Página feita à mão (como a da Dra. Kênia): coloque o HTML em `p/templates/custom/<slug>.html`,
  as fotos em `p/img/<slug>/` e insira a linha com `template = 'custom/<slug>'`.
