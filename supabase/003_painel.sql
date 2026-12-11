-- Painel de envios (saffier.cc/p/painel.php)
-- Cole tudo no SQL Editor do projeto e clique em Run. Pode rodar mais de uma vez.
-- Depois defina a senha do painel (passo 5, no fim deste arquivo).

create extension if not exists pgcrypto with schema extensions;

-- 1. Quem recebeu o e-mail (o pvmedserver envia esta lista ao fim de cada rodada) ----

create table if not exists public.envios (
  cnpj        text primary key,
  email       text not null,
  slug        text,
  status      text not null,              -- enviado | recusado
  enviado_em  timestamptz not null,
  atualizado_em timestamptz not null default now()
);
create index if not exists envios_enviado_em_idx on public.envios (enviado_em desc);

-- 2. Senha e sessões do painel ---------------------------------------------------------

create table if not exists public.painel_senha (
  id          int primary key default 1 check (id = 1),
  senha_hash  text not null
);

create table if not exists public.painel_sessoes (
  token_hash  text primary key,
  expira_em   timestamptz not null
);

create table if not exists public.painel_tentativas (
  id          bigint generated always as identity primary key,
  criado_em   timestamptz not null default now()
);

alter table public.envios            enable row level security;
alter table public.painel_senha      enable row level security;
alter table public.painel_sessoes    enable row level security;
alter table public.painel_tentativas enable row level security;
revoke all on public.envios, public.painel_senha, public.painel_sessoes, public.painel_tentativas
  from anon, authenticated;
-- O pvmedserver (chave sb_secret_) grava a lista de envios.
grant select, insert, update on public.envios to service_role;

-- 3. Funções que o painel usa ----------------------------------------------------------

-- Confere a senha e devolve um token de sessão (válido por 12 horas).
-- Depois de 10 senhas erradas em 15 minutos, recusa tudo até a janela passar.
create or replace function public.painel_entrar(p_senha text)
returns text
language plpgsql
volatile
security definer
set search_path = public, extensions
as $$
declare
  v_hash  text;
  v_token text;
begin
  delete from public.painel_tentativas where criado_em < now() - interval '1 day';
  delete from public.painel_sessoes where expira_em < now();

  if (select count(*) from public.painel_tentativas
       where criado_em > now() - interval '15 minutes') >= 10 then
    return null;
  end if;

  select senha_hash into v_hash from public.painel_senha where id = 1;
  if v_hash is null or p_senha is null or crypt(p_senha, v_hash) <> v_hash then
    insert into public.painel_tentativas default values;
    return null;
  end if;

  v_token := encode(gen_random_bytes(32), 'hex');
  insert into public.painel_sessoes (token_hash, expira_em)
  values (encode(digest(v_token, 'sha256'), 'hex'), now() + interval '12 hours');
  return v_token;
end;
$$;

create or replace function public.painel_sair(p_token text)
returns void
language sql
volatile
security definer
set search_path = public, extensions
as $$
  delete from public.painel_sessoes
   where token_hash = encode(digest(coalesce(p_token, ''), 'sha256'), 'hex');
$$;

-- Lista de envios com as aberturas da prévia. Devolve null se o token não vale.
create or replace function public.painel_envios(p_token text)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, extensions
as $$
begin
  if not exists (select 1 from public.painel_sessoes
                  where token_hash = encode(digest(coalesce(p_token, ''), 'sha256'), 'hex')
                    and expira_em > now()) then
    return null;
  end if;

  return coalesce((
    select jsonb_agg(l order by l.enviado_em desc)
    from (
      select e.enviado_em, e.status, e.email, e.slug, e.cnpj,
             coalesce(p.nome, e.slug)        as nome,
             p.template                      as ramo,
             p.dados->>'bairro'              as bairro,
             p.dados->>'telefone'            as telefone,
             count(v.id) filter (where not v.robo)      as aberturas,
             min(v.criado_em) filter (where not v.robo) as primeira_abertura,
             max(v.criado_em) filter (where not v.robo) as ultima_abertura
      from public.envios e
      left join public.previas p on p.slug = e.slug
      left join public.visitas v on v.slug = e.slug
      group by e.cnpj, p.slug
      order by e.enviado_em desc
      limit 5000
    ) l
  ), '[]'::jsonb);
end;
$$;

revoke all on function public.painel_entrar(text)  from public;
revoke all on function public.painel_sair(text)    from public;
revoke all on function public.painel_envios(text)  from public;
grant execute on function public.painel_entrar(text)  to anon;
grant execute on function public.painel_sair(text)    to anon;
grant execute on function public.painel_envios(text)  to anon;

-- Só para rodar aqui no SQL Editor: define ou troca a senha do painel.
create or replace function public.painel_definir_senha(p_senha text)
returns void
language sql
volatile
security definer
set search_path = public, extensions
as $$
  insert into public.painel_senha (id, senha_hash) values (1, crypt(p_senha, gen_salt('bf', 10)))
  on conflict (id) do update set senha_hash = excluded.senha_hash;
  delete from public.painel_sessoes;
$$;
revoke all on function public.painel_definir_senha(text) from public, anon, authenticated;

notify pgrst, 'reload schema';

-- 4. Permissões que faltavam no 001 (projetos novos não dão acesso automático) ----------

grant select, insert, update on public.previas to service_role;
grant select on public.visitas, public.visitas_resumo to service_role;

-- 5. Senha do painel: rode SEPARADO, trocando o texto pela sua senha (use uma longa). ----
-- select public.painel_definir_senha('troque-por-uma-senha-longa');
