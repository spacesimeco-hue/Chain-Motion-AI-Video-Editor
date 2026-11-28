import test from 'node:test';
import assert from 'node:assert/strict';
import {aspectRatios,resolutions,imageDimensions} from '../static/image-size.js';
test('all image presets satisfy model ranges, aspect ratios, and 32-pixel alignment',()=>{
 for(const model of ['minimax','qwen','krea'])for(const aspect of aspectRatios)for(const resolution of resolutions(model)){
  const {width,height}=imageDimensions(model,aspect,resolution),[a,b]=aspect.split(':').map(Number);
  assert.equal(width%32,0);assert.equal(height%32,0);
  assert.ok(Math.abs(width/height/(a/b)-1)<.06,`${model} ${aspect} ${resolution}`);
  if(model==='minimax'){
   assert.ok(width*height>=4e6&&width*height<=20e6);
   assert.ok(Math.abs(width*height/(resolution*1e6)-1)<.04);
  }else assert.equal(Math.max(width,height),resolution*1024);
 }
});
