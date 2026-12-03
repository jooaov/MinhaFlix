"""Checks ranges backed by verified torrent pieces; does not serve incomplete bytes."""
import time,struct

def available(states, piece_size, offset, start, end):
 if piece_size<=0 or start<0 or end<start:return False
 first=(offset+start)//piece_size; last=(offset+end)//piece_size
 return last<len(states) and all(x==2 for x in states[first:last+1])

def mp4_faststart(path, verified_length):
 # Only inspect bytes already verified by qBittorrent. Stop before media data.
 with path.open('rb') as f:
  pos=0; has_ftyp=False
  while pos+8<=verified_length:
   f.seek(pos); h=f.read(8)
   if len(h)!=8:return False
   size,kind=struct.unpack('>I4s',h);header=8
   if size==1:
    if pos+16>verified_length:return False
    data=f.read(8)
    if len(data)!=8:return False
    size=struct.unpack('>Q',data)[0];header=16
   if size<header or pos+size>verified_length:return False
   if kind==b'ftyp':has_ftyp=True
   if kind==b'moov':return has_ftyp
   if kind==b'mdat':return False
   pos+=size
 return False

def contiguous(states,piece_size,offset,size):
 if piece_size<=0 or size<=0:return 0
 index=offset//piece_size
 if index>=len(states) or states[index]!=2:return 0
 end=index
 while end<len(states) and states[end]==2:end+=1
 return min(size,max(0,end*piece_size-offset))
