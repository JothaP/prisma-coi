alter table public.prisma_pendencias
    add column visualizado_em timestamptz;
alter table public.prisma_pendencias_reaberturas
    add column visualizado_em timestamptz;

create or replace function public.prisma_m10_registrar_reabertura()
returns trigger language plpgsql security invoker set search_path = '' as $$
begin
    insert into public.prisma_pendencias_reaberturas
        (id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,reaberto_em,reaberto_por,direcionado_a,visualizado_em)
    values (old.id,old.versao,old.titulo,old.descricao,old.criado_em,old.criado_por,
            old.atendido_em,old.atendido_por,new.atualizado_em,new.atualizado_por,old.direcionado_a,old.visualizado_em);
    return new;
end;
$$;

-- A confirmação vale somente para o destinatário, conteúdo e ciclo atuais.
create function public.prisma_m10_validar_leitura()
returns trigger language plpgsql security invoker set search_path = '' as $$
begin
    if new.direcionado_a is distinct from old.direcionado_a
       or new.titulo is distinct from old.titulo or new.descricao is distinct from old.descricao
       or (old.atendido_em is not null and new.atendido_em is null) then
        new.visualizado_em := null;
    elsif new.visualizado_em is distinct from old.visualizado_em then
        if new.direcionado_a is null or new.atualizado_por is distinct from new.direcionado_a
           or new.atendido_em is not null or old.visualizado_em is not null then
            raise exception 'Confirmação de leitura inválida';
        end if;
        new.visualizado_em := statement_timestamp();
    end if;
    return new;
end;
$$;
revoke all on function public.prisma_m10_validar_leitura() from public, anon, authenticated;
create trigger prisma_m10_leitura before update on public.prisma_pendencias
for each row execute function public.prisma_m10_validar_leitura();

create or replace view public.prisma_pendencias_total with (security_invoker=true) as
select count(*) as total,
       coalesce(array_agg(distinct direcionado_a) filter (where direcionado_a is not null), '{}'::uuid[]) as destinatarios,
       coalesce(array_agg(distinct direcionado_a) filter (where direcionado_a is not null and visualizado_em is null), '{}'::uuid[]) as sem_confirmacao
from public.prisma_pendencias where atendido_em is null;

create or replace view public.prisma_pendencias_lista with (security_invoker=true) as
select p.id,p.titulo,p.descricao,p.versao,p.criado_em,p.atualizado_em,p.atendido_em,p.criado_por,
       c.nome as criador,p.direcionado_a,d.nome as destinatario,p.visualizado_em
from public.prisma_pendencias p
left join public.prisma_perfis c on c.id=p.criado_por
left join public.prisma_perfis d on d.id=p.direcionado_a
where p.atendido_em is null;

create or replace view public.prisma_pendencias_historico with (security_invoker=true) as
select h.id,h.versao,h.titulo,h.descricao,h.criado_em,h.criado_por,h.atendido_em,h.atendido_por,
       h.reaberto_em,c.nome as criador,a.nome as atendente,h.direcionado_a,d.nome as destinatario,h.visualizado_em
from (
    select id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,
           null::timestamptz as reaberto_em,direcionado_a,visualizado_em
    from public.prisma_pendencias where atendido_em is not null
    union all
    select id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,reaberto_em,direcionado_a,visualizado_em
    from public.prisma_pendencias_reaberturas
) h
left join public.prisma_perfis c on c.id=h.criado_por
left join public.prisma_perfis a on a.id=h.atendido_por
left join public.prisma_perfis d on d.id=h.direcionado_a;

revoke all on public.prisma_pendencias_total,public.prisma_pendencias_lista,public.prisma_pendencias_historico
from public,anon,authenticated;
grant select on public.prisma_pendencias_total,public.prisma_pendencias_lista,public.prisma_pendencias_historico to service_role;
notify pgrst,'reload schema';
