import type { ImportedFile } from "./importedFiles";

const DB_NAME = "nlp-agent.imported-documents.v1";
const STORE = "documents";
let opening: Promise<IDBDatabase> | undefined;

function openDatabase() {
  if (!opening) {
    opening = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, 1);
      request.onupgradeneeded = () => request.result.createObjectStore(STORE);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => { db.close(); opening = undefined; };
        resolve(db);
      };
    }).catch((error: unknown) => { opening = undefined; throw error; });
  }
  return opening;
}

async function transaction<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>) {
  const db = await openDatabase();
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction(STORE, mode);
    const result = action(tx.objectStore(STORE));
    tx.oncomplete = () => resolve(result.result);
    tx.onabort = () => reject(tx.error ?? new Error("浏览器未能保存文件更改"));
    tx.onerror = () => reject(tx.error ?? result.error);
  });
}

// Each key is [workspace storage key, UUID]. An array sorts after any string ID.
function scopeRange(scope: string) {
  return IDBKeyRange.bound([scope], [scope, []]);
}

export function loadImportedDocuments(scope: string): Promise<ImportedFile[]> {
  return transaction("readonly", (store) => store.getAll(scopeRange(scope)));
}

export function deleteImportedDocuments(scope: string, id?: string) {
  return transaction("readwrite", (store) => store.delete(id ? [scope, id] : scopeRange(scope)));
}
