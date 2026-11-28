"""Configurable Image Studio loaders; defaults follow the supplied workflows."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent/'Work Flows'
LOADER_INPUTS={'model':('UNETLoader','unet_name'),'clip':('CLIPLoader','clip_name'),'vae':('VAELoader','vae_name')}
SOURCES={'minimax':('image_minimax_h3_image_t2i.json',{'model':'23:1','clip':'23:2','vae':'23:3'}),
         'qwen':('image_qwen_image_2_1_image_edit.json',{'model':'459:451','clip':'459:453','vae':'459:454'}),
         'krea':('image_krea2_turbo_t2i.json',{'model':'30:10','clip':'30:11','vae':'30:12'})}
DEFAULT_IMAGE_MODELS={}
IMAGE_MODEL_INPUTS={}
for model,(filename,nodes) in SOURCES.items():
    graph=json.loads((ROOT/filename).read_text())
    for role,node in nodes.items():
        key=f'image_{model}_{role}'
        IMAGE_MODEL_INPUTS[key]=LOADER_INPUTS[role]
        DEFAULT_IMAGE_MODELS[key]=graph[node]['inputs'][LOADER_INPUTS[role][1]]
