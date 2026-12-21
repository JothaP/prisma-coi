create table public.prisma_alertas_farol (
    id text primary key,
    dia date not null,
    unidade text not null check (unidade in ('THE','TIM','API')),
    localidade text not null,
    ordens jsonb not null check (jsonb_typeof(ordens)='array'),
    publicado_em timestamptz not null default clock_timestamp()
);
create index prisma_alertas_farol_publicacao on public.prisma_alertas_farol(publicado_em,id);
alter table public.prisma_alertas_farol enable row level security;
revoke all on public.prisma_alertas_farol from public,anon,authenticated,service_role;
grant select,insert on public.prisma_alertas_farol to service_role;

-- Fila de entrega transitória, sem alteração das O.S. ou das fichas.
create function public.prisma_expirar_alertas_farol() returns trigger
language plpgsql security definer set search_path='' as $$
begin
    delete from public.prisma_alertas_farol where publicado_em < now() - interval '2 days';
    return null;
end;
$$;
revoke all on function public.prisma_expirar_alertas_farol() from public,anon,authenticated;
create trigger expirar_alertas_farol after insert on public.prisma_alertas_farol
for each statement execute function public.prisma_expirar_alertas_farol();
notify pgrst, 'reload schema';
