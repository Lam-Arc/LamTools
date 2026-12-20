"""Bounded, single-speaker Qwen3-TTS adaptation and private GGUF export."""
# user:“做，然后找卡提的音频素材实测”+(使用经过验证的本机训练方法，输入不再依赖指定语料目录或角色)。
from __future__ import annotations
import collections
import hashlib
import json
import math
from pathlib import Path
import random
import struct

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torch.utils.checkpoint import checkpoint
from tokenizers import Tokenizer, Regex, models, pre_tokenizers, decoders

def parse(g,positions=None):
 def ints(fmt):
  b=struct.Struct('<'+fmt)
  return b.unpack(g.read(b.size))[0]
 def string():return g.read(ints('Q')).decode('utf8','replace')
 def val(k):
  if k==8:return string()
  if k==9:
   item=ints('I');n=ints('Q');return [val(item)for i in range(n)]
  return ints({0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}[k])
 assert g.read(4)==b'GGUF'
 v=ints('I');nt=ints('Q');nk=ints('Q')
 assert v==3 and 1<=nt<100000 and nk<10000
 meta={}
 for i in range(nk):
  key=string();kind=ints('I');meta[key]=val(kind)
 tensors={}
 for i in range(nt):
  name=string();nd=ints('I');shape=tuple(ints('Q')for j in range(nd));kind=ints('I');off=ints('Q')
  if positions is not None: positions[name]=g.tell()-12
  tensors[name]=(shape[::-1],kind,off)
 align=meta.get('general.alignment',32);start=-(-g.tell()//align)*align
 return meta,{k:(s,t,start+o)for k,(s,t,o)in tensors.items()}

device='cuda';dtype=torch.bfloat16
torch.manual_seed(20261217);torch.set_num_threads(2)
SEED = 20261217
def q8tensor(g,s,t,o):
 g.seek(o)
 count=math.prod(s)
 if t==0:x=np.fromfile(g,'<f4',count=count)
 elif t==1:x=np.fromfile(g,'<f2',count=count).astype('float32')
 elif t==8:
  # GGML Q8_0 blocks have a float16 scale plus 32 signed codes.
  p=np.fromfile(g,dtype=[('d','<f2'),('q','i1',(32,))],count=count//32)
  x=p['q'].astype('float32')*p['d'].astype('float32')[:,None]
 else:raise ValueError(t)
 return torch.from_numpy(x.reshape(s)).to(device=device,dtype=dtype)
def ggparam(s):
 s=s.replace('talker.model.layers.','talker.blk.').replace('.self_attn.q_proj.','.attn_q.').replace('.self_attn.k_proj.','.attn_k.').replace('.self_attn.v_proj.','.attn_v.').replace('.self_attn.o_proj.','.attn_output.')
 s=s.replace('.mlp.gate_proj.','.ffn_gate.').replace('.mlp.up_proj.','.ffn_up.').replace('.mlp.down_proj.','.ffn_down.')
 s=s.replace('.self_attn.q_norm.','.attn_q_norm.').replace('.self_attn.k_norm.','.attn_k_norm.').replace('.input_layernorm.','.attn_norm.').replace('.post_attention_layernorm.','.ffn_norm.')
 s=s.replace('talker.model.norm.','talker.output_norm.').replace('talker.model.text_embedding.','talker.text_embd.').replace('talker.model.codec_embedding.','talker.codec_embd.').replace('talker.text_projection.linear_fc','talker.text_proj.fc').replace('talker.code_predictor.model.codec_embedding.','code_pred.codec_embd.')
 return s
def takeweight(k):
 return k=='talker.codec_head.weight' or k.startswith(('talker.model.','talker.text_projection.','talker.code_predictor.model.codec_embedding.'))
def rope(length):
 pos=torch.arange(length,dtype=torch.float32,device=device)
 inv=1e6**(-torch.arange(64,device=device).float()/64)
 phase=pos[:,None]*inv[None]
 return torch.cos(phase).to(dtype),torch.sin(phase).to(dtype)
def apply(x,cos,sin):
 a,b=x.chunk(2,dim=-1)
 return torch.cat((a*cos-b*sin,b*cos+a*sin),-1)
def rms(x,w):return F.rms_norm(x,(x.size(-1),),w,1e-6)
class Adapter(nn.Module):
 def __init__(self,src,rank,alpha):
  super().__init__(); self.rank=rank;self.alpha=alpha
  self.a=nn.Parameter(torch.empty(rank,src.shape[1],device=device,dtype=torch.float32))
  self.b=nn.Parameter(torch.zeros(src.shape[0],rank,device=device,dtype=torch.float32))
  nn.init.kaiming_uniform_(self.a,a=math.sqrt(5))
 def forward(self,x):return F.linear(F.linear(x,self.a.to(dtype)),self.b.to(dtype))*(self.alpha/self.rank)
 def delta(self):return (self.b@self.a)*(self.alpha/self.rank)
class Block(nn.Module):
 def __init__(self,w,k,rank=0):
  super().__init__();self.k=k;self.a=nn.ModuleDict()
  pre=f'talker.model.layers.{k}.'
  self.w={n[len(pre):-7]:v for n,v in w.items()if n.startswith(pre)and n.endswith('.weight')}
  if rank:
   for t in ['q','v']:
    self.a[t]=Adapter(self.w[f'self_attn.{t}_proj'],rank,rank*1.5)
 def forward(self,x,c,s):
  w=self.w;u=rms(x,w['input_layernorm'])
  vec=[]
  for t in ('q','k','v'):
   v=F.linear(u,w[f'self_attn.{t}_proj'])
   if t in self.a:v=v+self.a[t](u)
   v=v.view(x.shape[0],x.shape[1],-1,128).transpose(1,2)
   if t!='v':v=apply(rms(v,w['self_attn.'+t+'_norm']),c,s)
   vec.append(v)
  q,k,v=vec
  r=F.scaled_dot_product_attention(q,k.repeat_interleave(2,1),v.repeat_interleave(2,1),is_causal=True)
  r=r.transpose(1,2).contiguous().view(x.shape[0],x.shape[1],-1)
  x=x+F.linear(r,w['self_attn.o_proj']);u=rms(x,w['post_attention_layernorm'])
  return x+F.linear(F.silu(F.linear(u,w['mlp.gate_proj']))*F.linear(u,w['mlp.up_proj']),w['mlp.down_proj'])
def prefill(w,input_ids,spk,code):
 text=[151644,77091,198]+[151671]*5+[151672]+input_ids+[151673,151671]
 audio=[2154,2156,2055,2157,None,2148]+[2148]*len(input_ids)+[2148,2149]
 def proj(u,i):
  prefix='talker.text_projection.linear_fc'+str(i)
  return F.linear(u,w[prefix+'.weight'],w[prefix+'.bias'])
 te=w['talker.model.text_embedding.weight'][text]
 te=proj(F.silu(proj(te,1)),2)
 ae=w['talker.model.codec_embedding.weight'][[i or 0 for i in audio]]
 ae=torch.cat((ae[:4],spk[None].to(dtype),ae[5:]),dim=0)
 prompt=torch.cat((te[:3],te[3:]+ae),0)
 if code is None:return prompt
 n=len(code);audio=w['talker.model.codec_embedding.weight'][code[:,0]]
 for k in range(15):
  audio=audio+w[f'talker.code_predictor.model.codec_embedding.{k}.weight'][code[:,k+1]]
 return torch.cat((prompt,audio+te[-1]),0)

_BLOCK_WEIGHTS = (
    "self_attn.q_proj", "self_attn.k_proj", "self_attn.v_proj", "self_attn.o_proj",
    "self_attn.q_norm", "self_attn.k_norm", "input_layernorm", "post_attention_layernorm",
    "mlp.gate_proj", "mlp.up_proj", "mlp.down_proj",
)


def open_base(path: Path):
    with path.open("rb") as f:
        meta, tensors = parse(f)
        names = [
            "talker.model.norm.weight", "talker.model.text_embedding.weight",
            "talker.model.codec_embedding.weight", "talker.codec_head.weight",
            *[f"talker.text_projection.linear_fc{i}.{t}" for i in (1, 2) for t in ("weight", "bias")],
            *[f"talker.code_predictor.model.codec_embedding.{i}.weight" for i in range(15)],
            *[f"talker.model.layers.{i}.{k}.weight" for i in range(28) for k in _BLOCK_WEIGHTS],
        ]
        weights = {key: q8tensor(f, *tensors[ggparam(key)]) for key in names}
    vocab = {token: i for i, token in enumerate(meta["tokenizer.ggml.tokens"])}
    merges = [tuple(row.split(" ", 1)) for row in meta["tokenizer.ggml.merges"]]
    tok = Tokenizer(models.BPE(vocab, merges, fuse_unk=False, byte_fallback=False))
    tok.pre_tokenizer = pre_tokenizers.Sequence([
        pre_tokenizers.Split(Regex(
            r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?+\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]++[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
        ), behavior="isolated", invert=False),
        pre_tokenizers.ByteLevel(add_prefix_space=False, trim_offsets=True, use_regex=False),
    ])
    tok.decoder = decoders.ByteLevel()
    return weights, tok


def decompose(path: Path):
    raw = np.fromfile(path, "u1")
    if not len(raw) or len(raw) % 22:
        raise ValueError("codec")
    v = np.unpackbits(raw, bitorder="little").reshape(-1, 11) @ (2 ** np.arange(11))
    return v.reshape(16, -1).T.astype("int64")


def speaker_origin(paths):
    usable = []
    for path in paths:
        x = np.fromfile(path, dtype="<f4")
        if x.shape == (2048,) and np.isfinite(x).all():
            usable.append(x)
    if not usable:
        raise ValueError("speaker")
    a = np.stack(usable)
    value = np.mean(a, axis=0)
    # A single atypical recording should not select the voice for the entire job.
    for _ in range(10):
        distance = np.maximum(np.linalg.norm(a - value, axis=1), .1)
        value = np.average(a, axis=0, weights=1 / distance)
    return torch.from_numpy(value.astype("float32")).to(device)


class VoiceAdaptation(nn.Module):
    def __init__(self, weights, origin, rank=8):
        super().__init__()
        self.weights = weights
        self.layers = nn.ModuleList(Block(weights, i, rank if i >= 8 else 0) for i in range(28))
        self.origin = origin
        self.shift = nn.Parameter(torch.zeros_like(origin))

    def loss(self, text, code):
        z = prefill(self.weights, text, self.origin + self.shift, code)[None]
        cos, sin = rope(z.shape[1])
        for i in range(0, 28, 4):
            layers = self.layers[i:i + 4]
            def block(x, layers=layers):
                for layer in layers:
                    x = layer(x, cos, sin)
                return x
            z = checkpoint(block, z, use_reentrant=False, preserve_rng_state=False) if self.training else block(z)
        hidden = rms(z[0, -len(code)-1:], self.weights["talker.model.norm.weight"])
        predictions = F.linear(hidden, self.weights["talker.codec_head.weight"]).float()
        expected = F.pad(code[:, 0], (0, 1), value=2150)
        return F.cross_entropy(predictions, expected) + .3 * self.shift.square().mean()

    def export(self, *, compact=False):
        embedding = (self.origin + self.shift).detach().cpu().numpy().astype("<f4")
        if compact:
            records = []
            for index, layer in enumerate(self.layers):
                for name, adapter in layer.a.items():
                    a = adapter.a.detach().float().cpu().numpy().astype("<f4")
                    b = adapter.b.detach().float().cpu().numpy().astype("<f4")
                    rank, width = a.shape
                    height, b_rank = b.shape
                    if rank != b_rank or rank != adapter.rank:
                        raise ValueError("format")
                    records.append((index, {"q": 0, "v": 1}[name], width, height, rank,
                                    adapter.alpha / rank, a.tobytes(), b.tobytes()))
            return embedding, records
        changes = {
            f"talker.blk.{index}.attn_{name}.weight": adapter.delta().detach().float().cpu().numpy()
            for index, layer in enumerate(self.layers) for name, adapter in layer.a.items()
        }
        return embedding, changes


def merge_weights(base: Path, path: Path, deltas):
    with base.open("rb") as source, path.open("xb") as out:
        entries = {}
        meta, tensors = parse(source, entries)
        start = min(row[2] for row in tensors.values())
        align = meta.get("general.alignment", 32)
        source.seek(0)
        header = bytearray(source.read(start))
        ordered = sorted(tensors, key=lambda key: tensors[key][2])
        out.write(header)
        remaining = set(deltas)
        for i, name in enumerate(ordered):
            shape, code, old = tensors[name]
            gap = out.tell() - start
            if gap % align:
                raise ValueError("base")
            source.seek(old)
            if name in deltas:
                delta = deltas[name]
                if code != 8 or tuple(delta.shape) != tuple(shape):
                    raise ValueError("base")
                raw = np.fromfile(source, dtype=[("d", "<f2"), ("q", "i1", (32,))],
                                  count=math.prod(shape) // 32)
                arr = (raw["q"].astype("float32") * raw["d"].astype("float32")[:, None]).reshape(shape)
                packed = (arr + delta).astype("<f2")
                if not np.isfinite(packed).all():
                    raise ValueError("train")
                out.write(packed.tobytes())
                out.write(b"\0" * ((-out.tell()) % align))
                code = 1
                remaining.remove(name)
            else:
                end = tensors[ordered[i + 1]][2] if i + 1 < len(ordered) else base.stat().st_size
                while old < end:
                    window = source.read(min(end - old, 8 * 1024**2))
                    if not window:
                        raise ValueError("base")
                    out.write(window)
                    old += len(window)
            struct.pack_into("<IQ", header, entries[name], code, gap)
        if remaining:
            raise ValueError("base")
        out.seek(0)
        out.write(header)


def train_model(base, train, validation, outputs, update, should_stop, epochs=4, *, compact=False):
    torch.set_num_threads(2)
    if not torch.cuda.is_available():
        raise ValueError("gpu")
    torch.manual_seed(SEED)
    torch.backends.cuda.matmul.allow_tf32 = True
    weight, tokenizer = open_base(base)
    origin = speaker_origin([x["speaker"] for x in train])
    adaptation = VoiceAdaptation(weight, origin)
    opt = torch.optim.AdamW(
        [{"params": adaptation.layers.parameters(), "lr": .00014},
         {"params": [adaptation.shift], "lr": .0025}],
        betas=(.9, .98), eps=1e-8, weight_decay=.01, fused=True,
    )
    def read(rows):
        result = []
        for r in rows:
            ids = tokenizer.encode(r["text"], add_special_tokens=False).ids
            audio = torch.from_numpy(decompose(r["codes"])).to(device)
            if not ids or len(ids) > 650 or not len(audio) or len(audio) > 625:
                raise ValueError("format")
            result.append((ids, audio))
        return result
    taught, exam = read(train), read(validation)
    def validate():
        adaptation.eval()
        with torch.inference_mode():
            return float(torch.stack([adaptation.loss(t, a) for t, a in exam]).mean())
    before = validate()
    step, hist = 0, []
    best = before
    selected = None
    for epoch in range(epochs):
        p = list(taught)
        random.Random(SEED + epoch).shuffle(p)
        adaptation.train()
        losses = []
        for t, a in p:
            if should_stop():
                raise InterruptedError
            step += 1
            opt.zero_grad(set_to_none=True)
            loss = adaptation.loss(t, a)
            loss.backward()
            nn.utils.clip_grad_norm_(adaptation.parameters(), 1., error_if_nonfinite=True)
            opt.step()
            losses.append(float(loss.detach()))
            update("training", 40 + int(46 * step / (epochs * len(taught))))
        val = validate()
        hist.append({"epoch": epoch + 1, "train": sum(losses)/len(losses), "held_out": val})
        if not math.isfinite(val):
            raise ValueError("train")
        if selected is None or val < best:
            best, selected = val, adaptation.export(compact=compact)
    if should_stop():
        raise InterruptedError
    embedding, delta = selected
    if compact:
        if not any(np.any(np.frombuffer(row[-2], dtype="<f4")) and
                   np.any(np.frombuffer(row[-1], dtype="<f4")) for row in delta):
            raise ValueError("quality")
    elif not any(np.any(d) for d in delta.values()):
        raise ValueError("quality")
    outputs.mkdir()
    embedding.tofile(outputs / "speaker.spk")
    update("packaging", 89)
    if compact:
        from .shared_base_adapter import ADAPTER, write
        write(outputs / ADAPTER, delta)
    else:
        merge_weights(base, outputs / "talker.gguf", delta)
    # Release VRAM before the renderer runs the trained voice.
    del adaptation, weight, opt
    torch.cuda.empty_cache()
    return {"counts": {"train": len(train), "holdout": len(validation)}, "baseline_holdout_loss": before,
            "selected_holdout_loss": best, "epochs": hist,
            "gpu_peak_mib": round(torch.cuda.max_memory_allocated()/2**20)}
