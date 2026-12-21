-- Cadastro operacional. A carga inicial dos loggers usa dados/loggers.csv, sem descartar linhas incompletas.
create table public.prisma_equipamentos_versoes (
 tipo text primary key check (tipo in ('pocos','loggers')),
 versao bigint not null default 1,
 atualizado_em timestamptz not null default now(),
 autor uuid
);
create table public.prisma_equipamentos (
 id uuid primary key default gen_random_uuid(),
 ordem bigint generated always as identity,
 tipo text not null references public.prisma_equipamentos_versoes(tipo),
 id_origem text not null default '',
 codigo text not null check (btrim(codigo) <> ''),
 detalhe text not null default '',
 municipio text not null,
 latitude text not null,
 longitude text not null
);
create index prisma_equipamentos_tipo_ordem on public.prisma_equipamentos(tipo,ordem);
alter table public.prisma_equipamentos enable row level security;
alter table public.prisma_equipamentos_versoes enable row level security;
revoke all on public.prisma_equipamentos, public.prisma_equipamentos_versoes from public, anon, authenticated;
grant select,insert,update,delete on public.prisma_equipamentos to service_role;
grant select,update on public.prisma_equipamentos_versoes to service_role;
insert into public.prisma_equipamentos_versoes(tipo) values ('pocos'),('loggers');
insert into public.prisma_equipamentos(tipo,id_origem,codigo,detalhe,municipio,latitude,longitude)
select 'pocos',coalesce(i."ID_POCO",''),i."IDENTIFICACAO_ATIVO",
 coalesce(nullif(trim(p.nome),''),i."NOME_POCO",''),i."MUNICIPIO",i."LATITUDE",i."LONGITUDE"
from public.prisma_ativos_importacao i
left join public.prisma_ativos p on p.planta=i."IDENTIFICACAO_ATIVO" and p.tipo='poco' and p.atualizado_por is not null;
insert into public.prisma_equipamentos(tipo,codigo,detalhe,municipio,latitude,longitude)
select 'pocos',planta,coalesce(nome,''),municipio,latitude::text,longitude::text
from public.prisma_ativos p where tipo='poco' and origem='cadastro_prisma'
and not exists(select from public.prisma_equipamentos e where e.codigo=p.planta);
do $$ begin
 if (select count(*) from public.prisma_equipamentos) <> 3770 then raise exception 'Verifique a carga inicial'; end if;
end $$;

create function public.prisma_ler_equipamentos(p_tipo text) returns jsonb
language sql stable security invoker set search_path='' as $$
 select jsonb_build_object('versao',v.versao,'itens',coalesce((
 select jsonb_agg(to_jsonb(e) order by e.ordem) from public.prisma_equipamentos e where e.tipo=v.tipo
 ),'[]'::jsonb)) from public.prisma_equipamentos_versoes v where v.tipo=p_tipo
$$;

create function public.prisma_gravar_equipamentos(p_tipo text,p_versao bigint,p_autor uuid,p_itens jsonb,p_excluir uuid default null)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare r record;
begin
 if p_autor is null or p_itens is null or (p_excluir is null) <> (jsonb_array_length(p_itens)>0)
 then raise exception 'Operação inválida'; end if;
 update public.prisma_equipamentos_versoes set versao=versao+1,autor=p_autor,atualizado_em=now()
 where tipo=p_tipo and versao=p_versao;
 if not found then return jsonb_build_object('conflito',true); end if;
 if p_excluir is not null then
  delete from public.prisma_equipamentos where tipo=p_tipo and id=p_excluir;
  if not found then raise exception 'Cadastro inexistente'; end if;
 else
  for r in select * from jsonb_to_recordset(p_itens) as x(id uuid,id_origem text,codigo text,detalhe text,municipio text,latitude text,longitude text)
  loop
   if trim(r.municipio)='' or not (abs(replace(r.latitude,',','.')::numeric) between 0 and 90
      and abs(replace(r.longitude,',','.')::numeric) between 0 and 180)
      or replace(r.latitude,',','.')::numeric=0 or replace(r.longitude,',','.')::numeric=0
   then raise exception 'Município ou coordenadas inválidas'; end if;
   if r.id is null then
    insert into public.prisma_equipamentos(tipo,id_origem,codigo,detalhe,municipio,latitude,longitude)
     values(p_tipo,r.id_origem,r.codigo,r.detalhe,r.municipio,r.latitude,r.longitude);
   else
    update public.prisma_equipamentos set id_origem=r.id_origem,codigo=r.codigo,detalhe=r.detalhe,
     municipio=r.municipio,latitude=r.latitude,longitude=r.longitude where tipo=p_tipo and id=r.id;
    if not found then raise exception 'Cadastro inexistente'; end if;
   end if;
  end loop;
 end if;
 return jsonb_build_object('versao',p_versao+1);
end $$;
revoke execute on function public.prisma_ler_equipamentos(text), public.prisma_gravar_equipamentos(text,bigint,uuid,jsonb,uuid) from public,anon,authenticated;
grant execute on function public.prisma_ler_equipamentos(text), public.prisma_gravar_equipamentos(text,bigint,uuid,jsonb,uuid) to service_role;
notify pgrst,'reload schema';
