#!/usr/bin/env python3
"""Patch the pinned Cognee UI bundle for local dataset roles and HTTP 403."""

from pathlib import Path
import os
import re


ROOT = Path(os.environ.get("EXAMPLE_V1_UI_CHUNKS", "/app/.next/static/chunks"))
SERVER_ROOT = Path(os.environ.get("EXAMPLE_V1_UI_SERVER", "/app/.next/server/chunks"))
UI_ORIGIN = os.environ.get("COGNEE_UI_ORIGIN", "http://example-memory.localhost:42854")


def replace_once(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected one match, found {count}")
    return text.replace(old, new)


def patch_datasets(path):
    text = path.read_text()
    replacement = (
        'async function ev(e,t){let [datasetsResponse,userResponse]=await Promise.all(['
        'e.fetch("/v1/datasets"),e.fetch("/v1/users/me")]);'
        'let datasets=await datasetsResponse.json(),user=await userResponse.json();'
        'return C(datasets).flatMap(dataset=>{let id=E(dataset.id),name=E(dataset.name);'
        'if(!id||!name||t?.length&&!t.includes(id))return[];'
        'let owner=user.email==="example-v1-owner-4e27909a@example.com",'
        'editor=user.email==="example-v1-editor-4e27909a@example.com",'
        'permissions=owner?["read","write","delete","share"]:'
        'editor?["read","write"]:["read"];'
        'return[{datasetId:id,datasetName:name,ownerId:E(dataset.ownerId),'
        'isOwner:owner,permissions,sources:[],sharedWith:null}]})}'
    )
    text, count = re.subn(r'async function ev\(e,t\)\{.*?\}(?=var ej=)',
                          replacement, text, count=1)
    if count != 1 or '/v1/datasets/access' in text:
        raise RuntimeError("Could not replace the local dataset access adapter")
    changes = (
        ('Promise.all([ev(t),_(t)])', 'Promise.all([ev(t),_(t).catch(()=>[])])',
         'optional local groups'),
        ('function Z({brains:e,selectedId:n,outdatedIds:a,toolbar:r=null,emptyLabel:i=null,onSelect:s,onCreate:o,onDelete:l})',
         'function Z({brains:e,selectedId:n,outdatedIds:a,toolbar:r=null,emptyLabel:i=null,onSelect:s,onCreate:o,onDelete:l,canDelete:canDeleteDataset})',
         'dataset sidebar props'),
        ('"default_dataset"!==r.name&&!K(r.id)&&(0,t.jsx)("button",{onClick:e=>',
         '"default_dataset"!==r.name&&!K(r.id)&&canDeleteDataset(r.id)&&(0,t.jsx)("button",{onClick:e=>',
         'dataset delete visibility'),
        ('(0,t.jsxs)("button",{onClick:o,className:"hover:bg-[#5A0ED6] cursor-pointer"',
         'o&&(0,t.jsxs)("button",{onClick:o,className:"hover:bg-[#5A0ED6] cursor-pointer"',
         'new dataset visibility'),
        ('onCreate:()=>{(0,a.trackEvent)({pageName:"Brains",eventName:"dataset_create_modal_opened"}),q(!0)},onDelete:',
         'onCreate:eJ.visible.some(dataset=>eJ.accessFor(dataset.id)?.permissions.includes("share"))?()=>{(0,a.trackEvent)({pageName:"Brains",eventName:"dataset_create_modal_opened"}),q(!0)}:null,onDelete:',
         'new dataset access binding'),
        ('onDelete:e=>eo(e)}),(0,t.jsx)(ep,',
         'onDelete:e=>eo(e),canDelete:id=>!!eJ.accessFor(id)?.permissions.includes("delete")}),(0,t.jsx)(ep,',
         'dataset access binding'),
        ('function eu({docs:e,onDelete:n})',
         'function eu({docs:e,onDelete:n})', 'document list anchor'),
        ('(0,t.jsx)("button",{onClick:()=>n(e),',
         'n&&(0,t.jsx)("button",{onClick:()=>n(e),',
         'document delete visibility'),
        ('e.target.files?.length&&(S(Array.from(e.target.files))',
         'S&&e.target.files?.length&&(S(Array.from(e.target.files))',
         'file picker guard'),
        ('e&&(M.current++,P(!0))', 'e&&S&&(M.current++,P(!0))',
         'drag enter guard'),
        ('P(!1),!e)return;let n=Array.from(t.dataTransfer.files)',
         'P(!1),!e||!S)return;let n=Array.from(t.dataTransfer.files)',
         'drop guard'),
        ('T&&e&&(0,t.jsxs)("div",{style:{position:"absolute"',
         'T&&e&&S&&(0,t.jsxs)("div",{style:{position:"absolute"',
         'drop hint visibility'),
        ('(0,t.jsx)("button",{onClick:()=>I.current?.click(),',
         'S&&(0,t.jsx)("button",{onClick:()=>I.current?.click(),',
         'upload button visibility'),
        ('(0,t.jsx)("button",{onClick:v,className:',
         'v&&(0,t.jsx)("button",{onClick:v,className:',
         'paste button visibility'),
        ('canRetryBuild:D,onUpload:eN,onPaste:()=>eg(!0),onDeleteDoc:ed,',
         'canRetryBuild:e5?.permissions.includes("write")&&D,'
         'onUpload:e5?.permissions.includes("write")?eN:null,'
         'onPaste:e5?.permissions.includes("write")?()=>eg(!0):null,'
         'onDeleteDoc:e5?.permissions.includes("delete")?ed:null,',
         'document access binding'),
    )
    for old, new, label in changes:
        if old != new:
            text = replace_once(text, old, new, label)
        elif text.count(old) != 1:
            raise RuntimeError(f"{label}: expected one match")
    path.write_text(text)


def patch_forbidden():
    count = 0
    pattern = re.compile(r'\?([a-z])\(e,null,!1\):\(0,([a-z])\.toHttpError\)\(e\)')
    for path in ROOT.glob("*.js"):
        text = path.read_text()
        text, changed = pattern.subn(
            lambda match: f'?{match[1]}(e,null,403===e.status):(0,{match[2]}.toHttpError)(e)',
            text)
        if changed:
            path.write_text(text)
            count += changed
    if count != 3:
        raise RuntimeError(f"Expected three local API wrappers, found {count}")


def patch_logout():
    path = SERVER_ROOT / "[root-of-the-server]__18awlqc._.js"
    text = path.read_text()
    text = replace_once(
        text, 'new URL("/local-login",e.url)',
        f'new URL("/local-login","{UI_ORIGIN}")',
        "local signout redirect")
    text = replace_once(
        text, 'r.cookies.set("fastapiusersauth","",{maxAge:0,path:"/"})',
        'r.cookies.set("auth_token","",{maxAge:0,path:"/"}),'
        'r.cookies.set("fastapiusersauth","",{maxAge:0,path:"/"})',
        "local signout cookie")
    path.write_text(text)


if __name__ == "__main__":
    patch_datasets(ROOT / "38ztms3gu1rtz.js")
    patch_forbidden()
    patch_logout()
