from PIL import Image, ImageDraw
from pathlib import Path

im = Image.new("RGBA", (512, 512))
d = ImageDraw.Draw(im)
d.rounded_rectangle((0,0,511,511),116,"#122C3A")
d.rounded_rectangle((65,88,447,365),48,"#65E4C1")
d.rounded_rectangle((94,117,418,336),22,"#122C3A")
d.rounded_rectangle((239,355,273,411),12,"#65E4C1")
d.rounded_rectangle((161,397,351,424),13,"#65E4C1")
d.line([(129,233),(192,233),(224,177),(274,278),(314,218),(382,218)],"#65E4C1",21,joint="curve")
im.save("desk.ico",sizes=[(x,x) for x in (16,24,32,48,64,128,256)])
folder=Path("android/res/drawable-nodpi")
folder.mkdir(exist_ok=True, parents=True)
im.resize((192,192),Image.Resampling.LANCZOS).save(folder/"icon.png")
