-- Prévias de site da Saffier (saffier.cc/p/<slug>)
-- Cole tudo no SQL Editor do projeto e clique em Run. Pode rodar mais de uma vez.

-- 1. Tabelas -------------------------------------------------------------------

create table if not exists public.previas (
  slug        text primary key check (slug ~ '^[a-z0-9-]{2,80}$'),
  template    text not null,                 -- 'estetica', 'restaurante', 'academia' ou 'custom/<slug>'
  dados       jsonb not null default '{}',   -- textos, cores e fotos já prontos para o template
  cnpj        text,
  nome        text,
  ativo       boolean not null default true,
  criado_em   timestamptz not null default now(),
  atualizado_em timestamptz not null default now()
);

create table if not exists public.visitas (
  id         bigint generated always as identity primary key,
  slug       text not null references public.previas(slug) on delete cascade,
  robo       boolean not null default false, -- pré-visualização de link (WhatsApp, Facebook) e buscadores
  navegador  text,
  origem     text,
  criado_em  timestamptz not null default now()
);
create index if not exists visitas_slug_idx on public.visitas (slug, criado_em desc);

-- 2. Acesso: a chave pública não lê nem grava as tabelas direto ------------------

alter table public.previas enable row level security;
alter table public.visitas enable row level security;
revoke all on public.previas from anon, authenticated;
revoke all on public.visitas from anon, authenticated;

-- 3. Funções que a página usa (só fazem o necessário) ----------------------------

-- Lê UMA prévia pelo slug (não dá para listar todas).
create or replace function public.get_previa(p_slug text)
returns table (slug text, template text, dados jsonb)
language sql
stable
security definer
set search_path = public
as $$
  select p.slug, p.template, p.dados
  from public.previas p
  where p.slug = p_slug and p.ativo
  limit 1;
$$;

-- Registra uma visita (só insere, não lê nada).
create or replace function public.registrar_visita(p_slug text, p_robo boolean, p_navegador text, p_origem text)
returns void
language sql
security definer
set search_path = public
as $$
  insert into public.visitas (slug, robo, navegador, origem)
  select p.slug, coalesce(p_robo, false), left(p_navegador, 300), left(p_origem, 300)
  from public.previas p
  where p.slug = p_slug and p.ativo;
$$;

revoke all on function public.get_previa(text) from public;
revoke all on function public.registrar_visita(text, boolean, text, text) from public;
grant execute on function public.get_previa(text) to anon;
grant execute on function public.registrar_visita(text, boolean, text, text) to anon;

-- 4. Relatório rápido: quem abriu a prévia ----------------------------------------

create or replace view public.visitas_resumo
with (security_invoker = true) as
select p.slug, p.nome, p.cnpj,
       count(v.id) filter (where not v.robo)              as aberturas,
       min(v.criado_em) filter (where not v.robo)         as primeira_abertura,
       max(v.criado_em) filter (where not v.robo)         as ultima_abertura
from public.previas p
left join public.visitas v on v.slug = p.slug
group by p.slug, p.nome, p.cnpj;
revoke all on public.visitas_resumo from anon, authenticated;

-- 5. Prévia de teste: Dra. Kênia Evelyn (página própria em p/templates/custom/) ---

insert into public.previas (slug, template, nome)
values ('dra-kenia-evelyn', 'custom/dra-kenia-evelyn', 'Dra. Kênia Evelyn')
on conflict (slug) do update set template = excluded.template, nome = excluded.nome, atualizado_em = now();
