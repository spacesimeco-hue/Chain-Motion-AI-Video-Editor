// K sizes describe the longest edge; MP sizes describe total pixel area.
export const aspectRatios=['1:1','16:9','9:16','4:3','3:4','3:2','2:3','21:9'];
export const resolutions=model=>model==='minimax'?[4,6,8,10,12,16,20]:[.5,1,1.5,2,3,4];
export function imageDimensions(model,aspect,resolution){
 const [a,b]=aspect.split(':').map(Number),ratio=a/b;
 if(model!=='minimax'){
  const edge=resolution*1024;
  return {width:Math.round((a>=b?edge:edge*ratio)/32)*32,height:Math.round((a>=b?edge/ratio:edge)/32)*32};
 }
 const target=resolution*1e6;
 let best=null,score=Infinity;
 // Find a 32-pixel grid size near the requested area and ratio, within 4–20 MP.
 for(let width=32;width<=8192;width+=32){
  const height=Math.round(width/ratio/32)*32,area=width*height;
  if(height<32||height>8192||area<4e6||area>20e6)continue;
  const error=Math.abs(Math.log(area/target))+2*Math.abs(Math.log(width/height/ratio));
  if(error<score){score=error;best={width,height};}
 }
 return best;
}
