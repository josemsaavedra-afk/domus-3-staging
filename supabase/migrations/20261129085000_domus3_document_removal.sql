alter table public.documents add column deletion_pending boolean not null default false;

-- Once the user confirms removal, preserve the row until all its original files
-- have been removed through the Storage API and link cleanup can commit.
create function private.domus3_freeze_deleting_document()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if old.deletion_pending then
    raise exception 'El documento está pendiente de eliminación.';
  end if;
  if new.deletion_pending and (
    new.id is distinct from old.id or
    new.household_id is distinct from old.household_id or
    new.storage_path is distinct from old.storage_path or
    new.series_id is distinct from old.series_id or
    new.extracted_data is distinct from old.extracted_data
  ) then
    raise exception 'La eliminación debe iniciarse sobre el documento sin modificar.';
  end if;
  return new;
end;
$$;

create trigger domus3_freeze_deleting_document
before update on public.documents
for each row execute function private.domus3_freeze_deleting_document();

create function private.domus3_prevent_link_to_deleting_document()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  pending boolean;
begin
  select d.deletion_pending into pending from public.documents d
  where d.id = new.document_id for update;
  if pending is distinct from false then
    raise exception 'El documento no está disponible para vincularlo.';
  end if;
  return new;
end;
$$;

create trigger domus3_prevent_link_to_deleting_document
before insert or update on public.document_movements
for each row execute function private.domus3_prevent_link_to_deleting_document();

create policy domus3_remove_confirmed_document_original
on storage.objects for delete to authenticated
using (
  bucket_id = 'household-documents' and exists (
    select 1 from public.documents d
    where d.id::text = (storage.foldername(name))[2]
      and d.household_id::text = (storage.foldername(name))[1]
      and d.deletion_pending
      and private.is_household_member(d.household_id)
  )
);

-- Take a shared row lock for uploads so a deletion request cannot race the
-- creation of another object under the same document prefix.
create function private.domus3_accept_document_upload(p_path text)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
begin
  perform 1 from public.documents d
  where d.id::text = (storage.foldername(p_path))[2]
    and d.household_id::text = (storage.foldername(p_path))[1]
    and not d.deletion_pending
    and private.is_household_member(d.household_id)
  for share;
  return found;
end;
$$;

revoke execute on function private.domus3_accept_document_upload(text) from public, anon;
grant execute on function private.domus3_accept_document_upload(text) to authenticated;

create policy domus3_block_upload_during_document_removal
on storage.objects as restrictive for insert to authenticated
with check (
  bucket_id <> 'household-documents' or private.domus3_accept_document_upload(name)
);

create policy domus3_remove_document_after_original
on public.documents for delete to authenticated
using (
  deletion_pending
  and private.is_household_member(household_id)
  and not exists (
    select 1 from storage.objects o
    where o.bucket_id = 'household-documents'
      and (storage.foldername(o.name))[1] = documents.household_id::text
      and (storage.foldername(o.name))[2] = documents.id::text
  )
);
grant delete on public.documents to authenticated;

create function public.domus3_remove_document(
  p_document_id uuid, p_household_id uuid, p_action text,
  p_expected_version timestamptz default null, p_allow_unlink boolean default false
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  doc public.documents%rowtype;
  linked boolean;
  paths text[];
begin
  if auth.uid() is null or not private.is_household_member(p_household_id) then
    raise exception 'No tienes acceso a este documento.';
  end if;
  select * into doc from public.documents
  where id = p_document_id and household_id = p_household_id for update;
  if not found then
    raise exception 'El documento ya no está disponible.';
  end if;
  if doc.storage_path is not null and (
    (storage.foldername(doc.storage_path))[1] is distinct from doc.household_id::text
    or (storage.foldername(doc.storage_path))[2] is distinct from doc.id::text
  ) then
    raise exception 'La ruta del original necesita revisión antes de eliminarlo.';
  end if;

  select coalesce(array_agg(o.name order by o.name), array[]::text[]) into paths
  from storage.objects o
  where o.bucket_id = 'household-documents'
    and (storage.foldername(o.name))[1] = doc.household_id::text
    and (storage.foldername(o.name))[2] = doc.id::text;

  if p_action = 'finish' then
    if not doc.deletion_pending or cardinality(paths) <> 0 then
      raise exception 'Aún queda por confirmar la eliminación del original.';
    end if;
    delete from public.document_movements where document_id = doc.id;
    delete from public.documents where id = doc.id and household_id = doc.household_id;
    if not found then raise exception 'No se pudo eliminar la ficha.'; end if;
    return jsonb_build_object('deleted', true);
  end if;

  linked := doc.series_id is not null or exists (
    select 1 from public.document_movements where document_id = doc.id
  ) or exists (
    select 1 from jsonb_array_elements(
      case when jsonb_typeof(doc.extracted_data->'drafts') = 'array'
        then doc.extracted_data->'drafts' else '[]'::jsonb end
    ) draft where draft->>'confirmed_series_id' is not null
  );
  if p_action = 'preview' then
    return jsonb_build_object('linked', linked, 'version', doc.updated_at);
  end if;
  if p_action is distinct from 'prepare' then
    raise exception 'Operación de eliminación desconocida.';
  end if;
  if linked and p_allow_unlink is distinct from true then
    raise exception 'Confirma la desvinculación del movimiento.';
  end if;
  if not doc.deletion_pending then
    if p_expected_version is null or doc.updated_at is distinct from p_expected_version then
      raise exception 'El documento cambió. Vuelve a comprobarlo antes de eliminarlo.';
    end if;
    update public.documents set deletion_pending = true where id = doc.id;
    if not found then raise exception 'No se pudo iniciar la eliminación.'; end if;
  end if;
  return jsonb_build_object('paths', to_jsonb(paths));
end;
$$;

revoke execute on function public.domus3_remove_document(uuid, uuid, text, timestamptz, boolean) from public, anon;
grant execute on function public.domus3_remove_document(uuid, uuid, text, timestamptz, boolean) to authenticated;
