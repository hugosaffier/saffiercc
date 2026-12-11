-- registrar_visita passa a devolver quantas vezes PESSOAS (não robôs) já abriram a prévia.
-- A página usa isso para mandar o aviso por e-mail só na primeira abertura.
-- Cole no SQL Editor e clique em Run.

drop function if exists public.registrar_visita(text, boolean, text, text);

create function public.registrar_visita(p_slug text, p_robo boolean, p_navegador text, p_origem text)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  n integer;
begin
  insert into public.visitas (slug, robo, navegador, origem)
  select p.slug, coalesce(p_robo, false), left(p_navegador, 300), left(p_origem, 300)
  from public.previas p
  where p.slug = p_slug and p.ativo;
  if not found then
    return 0;
  end if;
  select count(*) into n from public.visitas v where v.slug = p_slug and not v.robo;
  return n;
end;
$$;

revoke all on function public.registrar_visita(text, boolean, text, text) from public;
grant execute on function public.registrar_visita(text, boolean, text, text) to anon;

-- Nome e contato da Dra. Kênia para o e-mail de aviso
update public.previas
   set dados = dados || '{"nome": "Dra. Kênia Evelyn", "telefone": "(21) 98391-6437"}'::jsonb,
       atualizado_em = now()
 where slug = 'dra-kenia-evelyn';

notify pgrst, 'reload schema';
