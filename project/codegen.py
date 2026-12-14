"""Direct JVM class-file emitter (version 49, no StackMapTable required)."""
from pathlib import Path
import re
import struct
from ir import wrap32

ARRAY = 'ImmutableIntArray'
DESCRIPTORS = {'int':'I','bool':'Z','int[]':'LImmutableIntArray;'}


def u1(n): return struct.pack('>B',n)
def u2(n): return struct.pack('>H',n)
def u4(n): return struct.pack('>I',n)


def descriptor(f):
    ret = '[I' if len(f.returns)>1 else DESCRIPTORS[f.returns[0][1]]
    return '(' + ''.join(DESCRIPTORS[t] for _,t in f.params) + ')' + ret


class Pool:
    def __init__(self):
        self.entries = []
        self.indices = {}

    def add(self,key,data):
        if key not in self.indices:
            self.entries.append(data)
            self.indices[key] = len(self.entries)
        return self.indices[key]

    def utf(self,s):
        b=s.encode('ascii')
        return self.add(('utf',s),b'\x01'+u2(len(b))+b)

    def cls(self,s):
        return self.add(('class',s),b'\x07'+u2(self.utf(s)))

    def integer(self,n):
        n=wrap32(n)
        return self.add(('int',n),b'\x03'+struct.pack('>i',n))

    def method(self,owner,name,desc):
        nt=self.add(('nt',name,desc),b'\x0c'+u2(self.utf(name))+u2(self.utf(desc)))
        return self.add(('method',owner,name,desc),b'\x0a'+u2(self.cls(owner))+u2(nt))

    def data(self):
        return u2(len(self.entries)+1)+b''.join(self.entries)


class Assembler:
    def __init__(self,pool):
        self.pool=pool
        self.code=bytearray()
        self.labels={}
        self.fixups=[]

    def op(self,*values): self.code.extend(values)
    def emit(self,opcode,operand): self.op(opcode); self.code.extend(u2(operand))
    def label(self,name): self.labels[name]=len(self.code)

    def jump(self,label):
        pos=len(self.code)
        self.op(0xc8,0,0,0,0) # goto_w
        self.fixups.append((pos,label))

    def branch(self,inverse,t,f):
        # Invert the conditional to skip a wide goto, then jump to false.
        self.op(inverse,0,8)
        self.jump(t); self.jump(f)

    def integer(self,n):
        n=wrap32(n)
        if -1<=n<=5: self.op(0x03+n)
        elif -128<=n<=127: self.op(0x10,n&255)
        elif -32768<=n<=32767: self.op(0x11); self.code.extend(struct.pack('>h',n))
        else: self.emit(0x13,self.pool.integer(n))

    def local(self,opcode,index):
        if index<=255: self.op(opcode,index)
        else: self.op(0xc4,opcode); self.code.extend(u2(index))

    def call(self,opcode,owner,name,desc):
        self.emit(opcode,self.pool.method(owner,name,desc))

    def finish(self):
        for pos,label in self.fixups:
            self.code[pos+1:pos+5]=struct.pack('>i',self.labels[label]-pos)
        if len(self.code)>65535: raise ValueError('Метод превышает 65535 байт')
        return bytes(self.code)


class ClassEmitter:
    def __init__(self,name,funcs):
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',name) or name in (ARRAY,'FunnyRunner'):
            raise ValueError('Недопустимое имя JVM-класса')
        self.name=name
        self.funcs=funcs
        self.pool=Pool()
        self.methods=[]
        self.needs_eq=False

    def method(self,name,desc,asm,locals_count,access=0x0009):
        code=asm.finish()
        attribute=u2(256)+u2(locals_count)+u4(len(code))+code+u2(0)+u2(0)
        self.methods.append(u2(access)+u2(self.pool.utf(name))+u2(self.pool.utf(desc))+u2(1)+u2(self.pool.utf('Code'))+u4(len(attribute))+attribute)

    def function(self,f):
        a=Assembler(self.pool)
        slots={name:i for i,name in enumerate(dict.fromkeys([n for n,_ in f.params]+list(f.types)))}
        def ty(x): return f.types[x] if isinstance(x,str) else 'int'
        def load(x):
            if isinstance(x,int): a.integer(x)
            else: a.local(0x19 if ty(x)=='int[]' else 0x15,slots[x])
        def store(x): a.local(0x3a if ty(x)=='int[]' else 0x36,slots[x])
        for name in slots:
            if name in {n for n,_ in f.params}: continue
            if ty(name)=='int[]':
                a.integer(0); a.op(0xbc,10)
                a.call(0xb8,ARRAY,'of','([I)LImmutableIntArray;')
            else: a.integer(0)
            store(name)
        for i in f.code:
            op=i.op
            if op=='label': a.label(i.aux)
            elif op=='jmp': a.jump(i.aux)
            elif op=='mov': load(i.args[0]); store(i.dst)
            elif op in ('add','sub','mul','div','neg'):
                for x in i.args: load(x)
                a.op({'add':0x60,'sub':0x64,'mul':0x68,'div':0x6c,'neg':0x74}[op]); store(i.dst)
            elif op in ('aload','alen','awith'):
                for x in i.args: load(x)
                name,desc={'aload':('get','(I)I'),'alen':('length','()I'),'awith':('with','(II)LImmutableIntArray;')}[op]
                a.call(0xb6,ARRAY,name,desc); store(i.dst)
            elif op=='call':
                for x in i.args: load(x)
                a.call(0xb8,self.name,i.aux,descriptor(self.funcs[i.aux]))
                if isinstance(i.dst,list):
                    # Keep tuple reference on stack until all values are unpacked.
                    for j,d in enumerate(i.dst):
                        a.op(0x59); a.integer(j); a.op(0x2e); store(d)
                    a.op(0x57)
                else: store(i.dst)
            elif op=='br':
                cmp,t,fal=i.aux
                for x in i.args: load(x)
                if ty(i.args[0])=='int[]':
                    self.needs_eq=True
                    a.call(0xb8,self.name,'$arrayEquals','(LImmutableIntArray;LImmutableIntArray;)Z')
                    a.branch(0x99 if cmp=='==' else 0x9a,t,fal)
                else:
                    a.branch({'==':0xa0,'!=':0x9f,'<':0xa2,'<=':0xa3,'>':0xa4,'>=':0xa1}[cmp],t,fal)
            elif op=='ret':
                if len(i.args)>1:
                    a.integer(len(i.args)); a.op(0xbc,10)
                    for j,x in enumerate(i.args):
                        a.op(0x59); a.integer(j); load(x); a.op(0x4f)
                    a.op(0xb0)
                else:
                    load(i.args[0]); a.op(0xb0 if f.returns[0][1]=='int[]' else 0xac)
            elif op=='trap':
                a.emit(0xbb,self.pool.cls('java/lang/AssertionError')); a.op(0x59)
                a.call(0xb7,'java/lang/AssertionError','<init>','()V'); a.op(0xbf)
            else: raise ValueError(f'Неизвестная инструкция {op}')
        self.method(f.name,descriptor(f),a,len(slots),0x000a if f.formula else 0x0009)

    def array_equals(self):
        a=Assembler(self.pool)
        a.local(0x19,0); a.call(0xb6,ARRAY,'length','()I'); a.local(0x36,2)
        a.local(0x19,1); a.call(0xb6,ARRAY,'length','()I'); a.local(0x15,2)
        a.branch(0xa0,'init','no')
        a.label('init'); a.integer(0); a.local(0x36,3)
        a.label('loop'); a.local(0x15,3); a.local(0x15,2); a.branch(0xa2,'compare','yes')
        a.label('compare')
        for index in (0,1):
            a.local(0x19,index); a.local(0x15,3); a.call(0xb6,ARRAY,'get','(I)I')
        a.branch(0xa0,'next','no')
        a.label('next'); a.op(0x84,3,1); a.jump('loop')
        a.label('no'); a.integer(0); a.op(0xac)
        a.label('yes'); a.integer(1); a.op(0xac)
        self.method('$arrayEquals','(LImmutableIntArray;LImmutableIntArray;)Z',a,4,0x000a)

    def build(self):
        for f in self.funcs.values(): self.function(f)
        if self.needs_eq: self.array_equals()
        this=self.pool.cls(self.name); parent=self.pool.cls('java/lang/Object')
        return b'\xca\xfe\xba\xbe'+u2(0)+u2(49)+self.pool.data()+u2(0x0031)+u2(this)+u2(parent)+u2(0)+u2(0)+u2(len(self.methods))+b''.join(self.methods)+u2(0)


def compile_class(funcs,name,out):
    data=ClassEmitter(name,funcs).build()
    path=Path(out)/f'{name}.class'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
    return path
