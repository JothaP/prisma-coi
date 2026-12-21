alter table public.prisma_equipamentos add column operacional boolean not null default true;
create or replace function public.prisma_gravar_equipamentos(p_tipo text,p_versao bigint,p_autor uuid,p_itens jsonb,p_excluir uuid default null)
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
  for r in select * from jsonb_to_recordset(p_itens) as x(id uuid,id_origem text,codigo text,detalhe text,municipio text,latitude text,longitude text,matricula text,operacional boolean)
  loop
   if p_tipo='loggers' and r.operacional is false and r.id is not null then
    update public.prisma_equipamentos set operacional=false where tipo=p_tipo and id=r.id;
    if not found then raise exception 'Cadastro inexistente'; end if;
    continue;
   end if;
   if trim(r.municipio)='' or not (abs(replace(r.latitude,',','.')::numeric) between 0 and 90
      and abs(replace(r.longitude,',','.')::numeric) between 0 and 180)
      or replace(r.latitude,',','.')::numeric=0 or replace(r.longitude,',','.')::numeric=0
   then raise exception 'Município ou coordenadas inválidas'; end if;
   if r.id is null then
    insert into public.prisma_equipamentos(tipo,id_origem,codigo,detalhe,municipio,latitude,longitude,matricula)
     values(p_tipo,r.id_origem,r.codigo,r.detalhe,r.municipio,r.latitude,r.longitude,
            case when p_tipo='pocos' then coalesce(r.matricula,'') else '' end);
   else
    update public.prisma_equipamentos set operacional=coalesce(r.operacional,operacional),id_origem=r.id_origem,codigo=r.codigo,detalhe=r.detalhe,
     municipio=r.municipio,latitude=r.latitude,longitude=r.longitude,
     matricula=case when p_tipo='pocos' then coalesce(r.matricula,matricula) else '' end where tipo=p_tipo and id=r.id;
    if not found then raise exception 'Cadastro inexistente'; end if;
   end if;
  end loop;
 end if;
 return jsonb_build_object('versao',p_versao+1);
end $$;
revoke execute on function public.prisma_ler_equipamentos(text), public.prisma_gravar_equipamentos(text,bigint,uuid,jsonb,uuid) from public,anon,authenticated;
grant execute on function public.prisma_ler_equipamentos(text), public.prisma_gravar_equipamentos(text,bigint,uuid,jsonb,uuid) to service_role;
notify pgrst,'reload schema';
