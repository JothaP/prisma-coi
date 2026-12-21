create table public.prisma_pendencias (
    id uuid primary key default gen_random_uuid(),
    titulo text not null check (char_length(btrim(titulo)) between 1 and 150),
    descricao text not null default '' check (char_length(descricao) <= 4000),
    criado_em timestamptz not null default now(),
    criado_por uuid not null,
    atualizado_em timestamptz not null default now(),
    atualizado_por uuid not null,
    atendido_em timestamptz,
    atendido_por uuid,
    versao integer not null default 1 check (versao > 0),
    check ((atendido_em is null) = (atendido_por is null))
);
create index prisma_pendencias_abertas on public.prisma_pendencias (criado_em,id)
where atendido_em is null;
alter table public.prisma_pendencias enable row level security;
revoke all on public.prisma_pendencias from public, anon, authenticated, service_role;
grant select,insert,update on public.prisma_pendencias to service_role;

create view public.prisma_pendencias_total with (security_invoker = true) as
select count(*) as total from public.prisma_pendencias where atendido_em is null;
revoke all on public.prisma_pendencias_total from public, anon, authenticated, service_role;
grant select on public.prisma_pendencias_total to service_role;
-- Incluir o módulo 10 no agendamento sem alterar as outras regras.
alter table public.prisma_manutencoes
    drop constraint manutencao_escopo_modulo,
    add constraint manutencao_escopo_modulo check (
      (escopo='global' and modulo is null) or
      (escopo='modulo' and modulo in ('1','2','3','4','5','6','7','8','9','10','teste','historico'))
    );

do $migration$
declare
    definicao text := pg_get_functiondef(
      'public.prisma_agendar_manutencao_tx(text,text,timestamptz,timestamptz,text,text,uuid)'::regprocedure);
    atual text := $list$coalesce(v_modulo,'') NOT IN ('1','2','3','4','5','6','7','8','9','teste')$list$;
    nova text := $list$coalesce(v_modulo,'') NOT IN ('1','2','3','4','5','6','7','8','9','10','teste')$list$;
begin
    if strpos(definicao, atual) = 0 then
        raise exception 'Revisar validação de módulos da manutenção';
    end if;
    execute replace(definicao, atual, nova);
end
$migration$;
notify pgrst, 'reload schema';

