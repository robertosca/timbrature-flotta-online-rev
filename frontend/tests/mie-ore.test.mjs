import { test } from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { create, act } from 'react-test-renderer';
import { createServer } from 'vite';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

test('registro: apertura, mesi, filtro, aggiornamento, chiusura', async () => {
  const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
  const vite=await createServer({root,server:{middlewareMode:true,watch:null},appType:'custom'});
  let tree;
  try {
    const {default:MieOre,meseItaliano}=await vite.ssrLoadModule('/src/MieOre.jsx');
    assert.equal(meseItaliano(new Date('2026-11-30T23:30:00Z')),'2026-12');
    const current=meseItaliano();
    const calls=[];
    const api=async(path)=>{
      const periodo=new URL(path,'http://local').searchParams.get('periodo');
      calls.push(periodo);
      return {periodo,totale_ore:periodo===current?8.93:0,giorni_lavorati:periodo===current?1:0,giorni_anomalia:0,giorni:[
        {data:periodo+'-01',ore:8.93,turni:[{id:1,cantiere:'Cantiere A',ingresso:periodo+'-01T08:00:00',uscita:periodo+'-01T17:56:00',ore:8.93,stato:'completo'}]},
        {data:periodo+'-02',ore:0,turni:[{id:2,cantiere:'Cantiere B',ingresso:periodo+'-02T08:00:00',uscita:null,ore:0,stato:'in_corso'}]},
        {data:periodo+'-03',ore:0,turni:[]}
      ]};
    };
    const props={api,attiva:true,revisione:0};
    await act(async()=>{tree=create(React.createElement(MieOre,props));});
    const total=()=>tree.root.findByProps({className:'mie-ore-total'}).findByType('strong').children.join('');
    const button=(label)=>tree.root.findAllByType('button').find(x=>x.props['aria-label']===label||x.children.includes(label));
    assert.equal(total(),'8:56');
    assert.equal(tree.root.findAllByProps({className:'mie-ore-day'}).length,3);
    await act(async()=>tree.root.findByProps({type:'checkbox'}).props.onChange({target:{checked:true}}));
    assert.equal(tree.root.findAllByProps({className:'mie-ore-day'}).length,2);
    await act(async()=>button('Mese precedente').props.onClick());assert.equal(total(),'0:00');
    await act(async()=>button('Mese successivo').props.onClick());assert.equal(total(),'8:56');
    const before=calls.length;
    await act(async()=>button('Aggiorna').props.onClick());assert.ok(calls.length>before);
    await act(async()=>tree.update(React.createElement(MieOre,{...props,revisione:1})));assert.equal(total(),'8:56');
    await act(async()=>tree.update(React.createElement(MieOre,{...props,attiva:false})));assert.equal(tree.toJSON(),null);
  } finally {if(tree) await act(async()=>tree.unmount()); await vite.close();}
});
