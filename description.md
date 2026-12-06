
in qgis, implement the following algorithm

I am given N shape files. Each represents a year.
Lets say that file Y1 represents year 1, Y2 for year 2 and so forth until year N.
Each of the shape files contains polygons.
We start by using Y0 and Y1.
We obtain three types of polygons by considering the ones in Y0 and Y1:
y1|y2:hm is the label for all polygons that are the subtraction (set difference) of polygons from y1 minus polygons of y2. 
y1_y2:ove is the label for all polygons that are the intersection between polygons of y1 and y2
y1_y2:non-ove is the lable for all polygons that are the subtraction (set difference) of  polygons from y2 minus polygons of y1. 
we also generate polygons for the geometric union of y1 and y2. Call this collection y1_y2 This collection of polygons will be used in the next step. 


Then, for y1_y2 and Y3 we do the same as we did for y1 and y2. Namely, obtain the three types of polygons:
y1_y2|y3:hm is the subtraction of y1_y2 - y3.
y1_y2_y3:ove is the intersection between y1_y2 and y3
y1_y2_y3:non-ove is the subtraction of y3 and y1_y2 
we also generate: y1_y2_y3, which is the geometric union of  y1_y2 and y3

This pattern keeps repeating until YN



The file figureExample.png contains an example for 3 years. 


```
import angr
proj = angr.Project("test01", auto_load_libs=True)
print(f"Arch: {proj.arch.name}")
```

```
simgr = proj.factory.simgr()
ACCEPTED = 0x400000 + 0x122d
simgr.explore(find=ACCEPTED)
if simgr.found:
    found = simgr.found[0]
    print(found.posix.dumps(0))    
else:
    print("No state reached the accepting address.")
```

```
print(found.solver.constraints)
```

Hay que explicar el asunto del lifting. Vex es el nombre del IR.

```
block = proj.factory.block(0x400000 + 0x11c9)
block.vex.pp()
state = proj.factory.blank_state(addr=0x400000 + 0x11c9)
succ = proj.factory.successors(state)
proj.factory.block(succ.successors[0].addr).vex.pp()
```



import angr
   4: proj = angr.Project("test01", auto_load_libs=True)
   5: proj.arch
   6: proj.entry
   7: hex(proj.entry)
   8: proj.filename
   9: proj.loader
  10: proj.loader.all_elf_objects
  11: proj.loader.aslr
  12: proj.loader.find_all_symbols
  13: proj.loader.find_symbol("main").name
  14: proj.loader.find_symbol("main").linked_addr
  15: hex(proj.loader.find_symbol("main").linked_addr)
  16: !objdump -d test01 -M intel | less
  17: proj.loader.find_object("Yeah")
  18: proj.loader.memory.find(b"elefante")
  19: proj.loader.memory.find(b"elefante")[0]
  20:
for a in proj.loader.memory.find(b"elefante"):
    hex(a)
  21:
for a in proj.loader.memory.find(b"elefante"):
    print(hex(a))
  22:
for a in proj.loader.memory.find(b"Yeah"):
    print(hex(a))
  23: target = 0x402039
  24:
cfg = proj.analyses.CFGFast(
    data_references=True,
    force_complete_scan=False,
    normalize=True,
)

for xref in cfg.kb.xrefs.get_xrefs_by_dst(target):
    print("used at instruction", hex(xref.ins_addr), "in block", hex(xref.block_addr))
  25: !objdump -d test01 -M intel | less
  26: ACCEPTED = 0x400000 + 0x122d
  27:
simgr.explore(find=ACCEPTED)
if simgr.found:
    found = simgr.found[0]
    print(found.posix.dumps(0))    
else:
    print("No state reached the accepting address.")
  28: simgr = proj.factory.simgr()
  29:
simgr.explore(find=ACCEPTED)
if simgr.found:
    found = simgr.found[0]
    print(found.posix.dumps(0))    
else:
    print("No state reached the accepting address.")
  30: history -n




simgr = proj.factory.simgr()
ACCEPTED = 0x401605
simgr.explore(find=ACCEPTED)
if simgr.found:
    found = simgr.found[0]
    print(found.posix.dumps(0))    
else:
    print("No state reached the accepting address.")



found = simgr.found[0]
print(found.posix.dumps(0)) 



Angr tiene la capacidad de *ejecutar simbolicamente* el binario leido. Al hacerlo, en cada paso ejecuta un *basic block* y lleva cuenta de las restricciones que se deben cumplir para llegar a ese bloque. Ademas lleva cuenta de estados: activo, deadend, found, avoid.


Cuando estamos usando el simulation_manager en angr, podemos ver el basic block del estado activo usando `simgr.active[0].block().pp()` y los constraints son un lista accesible bajo `solver.constraints`. 




`proj.loader.find_symbol("main").rebased_addr`