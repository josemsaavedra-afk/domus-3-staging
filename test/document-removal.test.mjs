import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {PGlite} from '@electric-sql/pglite';

const migration=readFileSync('supabase/migrations/20261129085000_domus3_document_removal.sql','utf8');
const home='10000000-0000-4000-8000-000000000001';
const other='10000000-0000-4000-8000-000000000002';
const id='20000000-0000-4000-8000-000000000001';
const next='20000000-0000-4000-8000-000000000002';
const plain='20000000-0000-4000-8000-000000000003';
const movement='30000000-0000-4000-8000-000000000001';
const version='2026-11-29T00:00:00Z';
const original=home+'/'+id+'/original.pdf';

test('document removal checks household and linkage and preserves the economic movement',async()=>{
 const db=new PGlite();
 try{
  await db.exec(`
   create role anon;
   create role authenticated;
   create schema auth;
   create schema private;
   create schema storage;
   grant usage on schema auth,private,storage to authenticated;
   create function auth.uid() returns uuid language sql stable as
     $$select nullif(current_setting('test.actor',true),'')::uuid$$;
   create function private.is_household_member(house uuid) returns boolean language sql stable as
     $$select auth.uid() is not null and house::text=current_setting('test.household',true)$$;
   create function storage.foldername(path text) returns text[] language sql immutable as
     $$select (string_to_array(path,'/'))[1:cardinality(string_to_array(path,'/'))-1]$$;
   create table public.movement_series(id uuid primary key);
   create table public.documents(id uuid primary key,household_id uuid not null,
    series_id uuid references public.movement_series,storage_path text,extracted_data jsonb,
    updated_at timestamptz not null);
   create table public.document_movements(document_id uuid references public.documents,series_id uuid references public.movement_series);
   create table storage.objects(bucket_id text not null,name text primary key);
   alter table public.documents enable row level security;
   alter table public.document_movements enable row level security;
   alter table storage.objects enable row level security;
   grant select,update on public.documents to authenticated;
   grant select,insert,delete on public.document_movements,storage.objects to authenticated;
   create policy document_read on public.documents for select to authenticated using(private.is_household_member(household_id));
   create policy document_update on public.documents for update to authenticated using(private.is_household_member(household_id));
   create policy link_access on public.document_movements for all to authenticated
    using(exists(select from public.documents d where d.id=document_id))
    with check(exists(select from public.documents d where d.id=document_id));
   create policy object_read on storage.objects for select to authenticated
    using(exists(select from public.documents d where d.id::text=(storage.foldername(name))[2]));
   create policy object_insert on storage.objects for insert to authenticated with check(true);
   insert into public.movement_series values ('${movement}');
   insert into public.documents values
    ('${id}','${home}','${movement}','${original}','{}','${version}'),
    ('${next}','${other}',null,null,'{}','${version}'),
    ('${plain}','${home}',null,null,'{}','${version}');
   insert into public.document_movements values ('${id}','${movement}');
   insert into storage.objects values ('household-documents','${original}');
  `);
  await db.exec(migration);
  await db.exec(`set role authenticated;set test.actor='${id}';set test.household='${home}'`);
  const remove=async(action,allow=false,date=version,doc=id,h=home)=>{
   const result=await db.query('select public.domus3_remove_document($1,$2,$3,$4,$5) as reply',[doc,h,action,date,allow]);
   return result.rows[0].reply;
  };
  await assert.rejects(remove('preview',false,version,next,other),/No tienes acceso/);
  assert.equal((await remove('preview')).linked,true);
  await assert.rejects(remove('prepare'),/Confirma la desvinculación/);
  await assert.rejects(remove('prepare',true,'2026-11-28T00:00:00Z'),/cambió/);
  assert.equal((await db.query('delete from storage.objects returning name')).rows.length,0);
  assert.deepEqual(await remove('prepare',true),{paths:[original]});
  await assert.rejects(remove('finish'),/queda por confirmar/);
  await assert.rejects(db.query('insert into public.document_movements values ($1,$2)',[id,movement]),/no está disponible/);
  await assert.rejects(db.query('insert into storage.objects values ($1,$2)',['household-documents',home+'/'+id+'/another.pdf']),/row-level security/);
  // Simulate the metadata acknowledgement supplied by the Storage API.
  assert.equal((await db.query('delete from storage.objects where name=$1 returning name',[original])).rows.length,1);
  assert.deepEqual(await remove('prepare',true),{paths:[]});
  assert.deepEqual(await remove('finish'),{deleted:true});
  assert.equal((await remove('preview',false,version,plain)).linked,false);
  await assert.rejects(remove('finish',false,version,plain),/queda por confirmar/);
  assert.deepEqual(await remove('prepare',false,version,plain),{paths:[]});
  assert.deepEqual(await remove('finish',false,version,plain),{deleted:true});
  await db.exec('reset role');
  assert.deepEqual((await db.query('select id from public.documents')).rows,[{id:next}]);
  assert.deepEqual((await db.query('select id from public.movement_series')).rows,[{id:movement}]);
  assert.equal((await db.query('select * from public.document_movements')).rows.length,0);
 }finally{await db.close()}
});
