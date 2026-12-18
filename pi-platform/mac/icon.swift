import Cocoa
for size in [16,32,128,256,512] {
    for scale in [1,2] {
        let n = CGFloat(size*scale)
        let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:Int(n),pixelsHigh:Int(n),bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:bitmap)
        let path = NSBezierPath(roundedRect:NSRect(x:n*0.06,y:n*0.06,width:n*0.88,height:n*0.88),xRadius:n*0.2,yRadius:n*0.2)
        NSGradient(starting:NSColor(red:0.09,green:0.13,blue:0.4,alpha:1),ending:NSColor(red:0.12,green:0.5,blue:0.88,alpha:1))!.draw(in:path,angle:60)
        let mark = NSBezierPath()
        mark.lineWidth = n*0.095
        mark.lineCapStyle = .round
        mark.lineJoinStyle = .round
        for (i,pt) in [[0.255,0.285],[0.255,0.7],[0.5,0.46],[0.745,0.7],[0.745,0.285]].enumerated() {
            let point = NSPoint(x:n*pt[0],y:n*pt[1])
            if i == 0 { mark.move(to:point) } else { mark.line(to:point) }
        }
        NSColor.white.setStroke()
        mark.stroke()
        NSColor.cyan.setFill()
        NSBezierPath(ovalIn:NSRect(x:n*0.443,y:n*0.245,width:n*0.114,height:n*0.114)).fill()
        let suffix = scale == 2 ? "@2x" : ""
        try bitmap.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:"\(CommandLine.arguments[1])/icon_\(size)x\(size)\(suffix).png"))
    }
}
