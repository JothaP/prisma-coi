-- Cada atendimento encerrado permanece consultável depois da reabertura.
create table public.prisma_pendencias_reaberturas (
    id uuid not null references public.prisma_pendencias(id),
    versao integer not null,
    titulo text not null,
    descricao text not null,
    criado_em timestamptz not null,
    criado_por uuid not null,
    atendido_em timestamptz not null,
    atendido_por uuid not null,
    reaberto_em timestamptz not null,
    reaberto_por uuid not null,
    primary key (id,versao)
);
alter table public.prisma_pendencias_reaberturas enable row level security;
revoke all on public.prisma_pendencias_reaberturas from public, anon, authenticated, service_role;
grant select, insert on public.prisma_pendencias_reaberturas to service_role;
create index prisma_pendencias_reaberturas_data on public.prisma_pendencias_reaberturas(atendido_em);
create index prisma_pendencias_atendidas_data on public.prisma_pendencias(atendido_em) where atendido_em is not null;

create function public.prisma_m10_registrar_reabertura() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
    insert into public.prisma_pendencias_reaberturas
        (id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,reaberto_em,reaberto_por)
    values (old.id,old.versao,old.titulo,old.descricao,old.criado_em,old.criado_por,
            old.atendido_em,old.atendido_por,new.atualizado_em,new.atualizado_por);
    return new;
end;
$$;
revoke execute on function public.prisma_m10_registrar_reabertura() from public, anon, authenticated;
grant execute on function public.prisma_m10_registrar_reabertura() to service_role;
create trigger prisma_m10_reabrir after update of atendido_em on public.prisma_pendencias
for each row when (old.atendido_em is not null and new.atendido_em is null)
execute function public.prisma_m10_registrar_reabertura();

create view public.prisma_pendencias_lista with (security_invoker=true) as
select p.id,p.titulo,p.descricao,p.versao,p.criado_em,p.atualizado_em,p.atendido_em,
       p.criado_por,c.nome as criador
from public.prisma_pendencias p left join public.prisma_perfis c on c.id=p.criado_por
where p.atendido_em is null;

create view public.prisma_pendencias_historico with (security_invoker=true) as
select h.*, c.nome as criador, a.nome as atendente
from (
    select id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,null::timestamptz as reaberto_em
    from public.prisma_pendencias where atendido_em is not null
    union all
    select id,versao,titulo,descricao,criado_em,criado_por,atendido_em,atendido_por,reaberto_em
    from public.prisma_pendencias_reaberturas
) h
left join public.prisma_perfis c on c.id=h.criado_por
left join public.prisma_perfis a on a.id=h.atendido_por;

revoke all on public.prisma_pendencias_lista,public.prisma_pendencias_historico from public,anon,authenticated,service_role;
grant select on public.prisma_pendencias_lista,public.prisma_pendencias_historico to service_role;
notify pgrst, 'reload schema';
