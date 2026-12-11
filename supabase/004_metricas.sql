-- Métricas do painel: MEI, ramo e tipo de e-mail em cada envio.
-- Cole tudo no SQL Editor do projeto e clique em Run. Pode rodar mais de uma vez.

alter table public.envios add column if not exists ramo           text;     -- estetica | restaurante | academia
alter table public.envios add column if not exists mei            boolean;
alter table public.envios add column if not exists email_gratuito boolean;  -- gmail etc. = texto "Site para..."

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
      select e.enviado_em, e.status, e.email, e.slug, e.cnpj, e.mei, e.email_gratuito,
             coalesce(p.nome, e.slug)                    as nome,
             coalesce(e.ramo, p.template)                as ramo,
             p.dados->>'bairro'                          as bairro,
             p.dados->>'telefone'                        as telefone,
             count(v.id) filter (where not v.robo)       as aberturas,
             min(v.criado_em) filter (where not v.robo)  as primeira_abertura,
             max(v.criado_em) filter (where not v.robo)  as ultima_abertura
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

revoke all on function public.painel_envios(text) from public;
grant execute on function public.painel_envios(text) to anon;

notify pgrst, 'reload schema';
