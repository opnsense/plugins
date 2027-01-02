PRAGMA journal_mode=WAL;
PRAGMA optimize;

create table if not exists filenames (
    fname text primary key,
    ftell integer,
    updated_at integer
);

create table if not exists events (
    id integer primary key,
    received_at integer,
    rid text,
    interface text,
    action text,
    direction text,
    ipversion integer,
    protoname text,
    src_ip text,
    src_port integer,
    dst_ip text,
    dst_port integer
);

create table if not exists events_ioc (
    id integer not null,
    code text not null,
    primary key (id, code)
) without rowid;
