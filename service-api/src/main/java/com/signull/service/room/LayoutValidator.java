package com.signull.service.room;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.common.ApiProblem;
import java.awt.BasicStroke;
import java.awt.geom.Area;
import java.awt.geom.Path2D;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/** schemaVersion1 평면도의 좌표·객체 회전·참조를 검사합니다. 스캔 포맷이나 탐지 정확도를 검증하지 않습니다. */
@Component
public class LayoutValidator {
    private static final double EPS=1e-9;

    /** 고사실과 같은 좌표계로 설치 초안 위치를 검사합니다. 장비 동작·탐지 가능 여부는 판정하지 않습니다.
     * @param layout schemaVersion1 고사실 배치
     * @param placement x/y/z/실제 boolean enabled와 선택 reason
     */
    public void validatePlacement(JsonNode layout,JsonNode placement) {
        try {
            validate(layout);
            if(placement==null || !placement.isObject() || !placement.path("enabled").isBoolean()) throw invalid();
            double width=positive(layout,"width"),depth=positive(layout,"depth"),height=positive(layout,"height");
            var point=new Point(coordinate(placement,"x",width),coordinate(placement,"y",depth));
            coordinate(placement,"z",height);
            if(!inside(point,polygon(layout.get("boundary"),width,depth))) throw invalid();
            if(placement.hasNonNull("reason") && (!placement.get("reason").isTextual() || placement.get("reason").asText().isBlank())) throw invalid();
        } catch(ApiProblem error) {
            throw new ApiProblem(HttpStatus.BAD_REQUEST,"INVALID_PLACEMENT","고사실 경계와 센서 설치 좌표·사용 여부를 확인해 주세요.",Map.of());
        }
    }

    /** 현재 평면도의 구조·좌표·참조와 중심 기준 시계 방향 회전을 검증합니다. 준비 완료 판정은 아닙니다.
     * @param layout schemaVersion1/m/FRONT_LEFT 평면도
     */
    public void validate(JsonNode layout) {
        if(layout==null || !layout.isObject() || !layout.path("schemaVersion").isIntegralNumber() || !layout.path("schemaVersion").canConvertToInt() || layout.path("schemaVersion").asInt()!=1
                || !layout.path("unit").asText().equals("m") || !layout.path("origin").asText().equals("FRONT_LEFT")) throw invalid();
        double width=positive(layout,"width"),depth=positive(layout,"depth"); positive(layout,"height");
        var boundary=polygon(layout.get("boundary"),width,depth);
        var ids=new HashSet<String>(); var desks=new HashSet<String>();
        for(var object:array(layout,"objects")) {
            String id=unique(object,"id",ids),type=text(object,"type");
            // x/y는 회전 전 좌상단입니다. 실제 형상이 내부라면 이 기준점 자체는 음수일 수 있습니다.
            double x=number(object.get("x")),y=number(object.get("y"));
            double w=positive(object,"width"),d=positive(object,"depth");
            double rotation=object.has("rotation") ? number(object.get("rotation")) : 0;
            if(rotation<=-180 || rotation>180) throw invalid();
            var box=rectangle(x,y,w,d,rotation);
            if(rotation==0) contained(box,boundary); else containedRotated(box,boundary);
            if(type.equals("DESK")) desks.add(id);
        }
        var labels=new HashSet<String>(); var positions=new HashSet<Point>();
        for(var seat:array(layout,"seats")) {
            unique(seat,"id",ids); unique(seat,"label",labels);
            var point=new Point(coordinate(seat,"x",width),coordinate(seat,"y",depth));
            if(!positions.add(point) || !inside(point,boundary)) throw invalid();
            if(seat.hasNonNull("deskId") && !desks.contains(text(seat,"deskId"))) throw invalid();
        }
        for(var zone:array(layout,"zones")) {
            unique(zone,"id",ids); text(zone,"type"); text(zone,"label");
            contained(polygon(zone.get("polygon"),width,depth),boundary);
        }
    }
    private JsonNode array(JsonNode node,String field) {
        var result=node.get(field); if(result==null || !result.isArray()) throw invalid(); return result;
    }
    private String text(JsonNode node,String field) {
        var value=node.get(field); if(value==null || !value.isTextual() || value.asText().isBlank()) throw invalid(); return value.asText();
    }
    private String unique(JsonNode node,String field,Set<String> values) {
        var value=text(node,field); if(!values.add(value)) throw invalid(); return value;
    }
    private double positive(JsonNode node,String field) { double value=number(node.get(field)); if(value<=0) throw invalid(); return value; }
    private double coordinate(JsonNode node,String field,double max) { double value=number(node.get(field)); if(value<0 || value>max) throw invalid(); return value; }
    private double number(JsonNode node) { if(node==null || !node.isNumber() || !Double.isFinite(node.doubleValue())) throw invalid(); return node.doubleValue()==0 ? 0 : node.doubleValue(); }
    /** y축이 아래로 향하는 평면에서 사각형 중심을 고정해 시계 방향으로 회전합니다. 입력 JSON은 변경하지 않습니다. */
    private List<Point> rectangle(double x,double y,double width,double depth,double degrees) {
        List<Point> result;
        if(degrees==0) result=List.of(new Point(x,y),new Point(x+width,y),new Point(x+width,y+depth),new Point(x,y+depth));
        else {
            double cx=x+width/2,cy=y+depth/2;
            double radians=Math.toRadians(degrees);
            double cos=degrees==180 ? -1 : Math.abs(degrees)==90 ? 0 : Math.cos(radians);
            double sin=degrees==180 ? 0 : degrees==90 ? 1 : degrees==-90 ? -1 : Math.sin(radians);
            result=new ArrayList<>();
            for(var offset:List.of(new Point(-width/2,-depth/2),new Point(width/2,-depth/2),new Point(width/2,depth/2),new Point(-width/2,depth/2)))
                result.add(new Point(cx+offset.x()*cos-offset.y()*sin,cy+offset.x()*sin+offset.y()*cos));
        }
        if(result.stream().anyMatch(p->!Double.isFinite(p.x()) || !Double.isFinite(p.y()))) throw invalid();
        return result;
    }
    private List<Point> polygon(JsonNode value,double width,double depth) {
        if(value==null || !value.isArray()) throw invalid();
        var points=new ArrayList<Point>();
        for(var pair:value) {
            if(!pair.isArray() || pair.size()!=2) throw invalid();
            var point=new Point(number(pair.get(0)),number(pair.get(1)));
            if(point.x()<0 || point.x()>width || point.y()<0 || point.y()>depth) throw invalid();
            points.add(point);
        }
        if(points.size()>1 && points.getFirst().equals(points.getLast())) points.removeLast();
        if(points.size()<3 || new HashSet<>(points).size()!=points.size()) throw invalid();
        double area=0;
        for(int i=0;i<points.size();i++) {
            var a=points.get(i); var b=points.get((i+1)%points.size()); area+=a.x()*b.y()-a.y()*b.x();
            for(int j=i+1;j<points.size();j++) {
                if(j==i+1 || (i==0 && j==points.size()-1)) continue;
                if(intersects(a,b,points.get(j),points.get((j+1)%points.size()))) throw invalid();
            }
        }
        if(!Double.isFinite(area) || Math.abs(area)<EPS) throw invalid();
        return points;
    }
    private void contained(List<Point> shape,List<Point> boundary) {
        if(shape.stream().anyMatch(p->!inside(p,boundary))) throw invalid();
        // 경계 꼭짓점 접촉·겹침에서는 엄격한 선분 교차 검사만으로 외부 면적을 찾지 못합니다.
        var outside=area(shape); outside.subtract(area(boundary));
        if(!outside.isEmpty()) throw invalid();
    }
    /** 회전 계산의 미세한 벽 접촉 오차를 1e-9m 경계 띠로 흡수하며 원문 좌표를 바꾸지 않습니다. */
    private void containedRotated(List<Point> shape,List<Point> boundary) {
        var outside=area(shape);
        if(outside.isEmpty()) throw invalid();
        var permitted=area(boundary);
        var border=new BasicStroke((float)(2*EPS),BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND).createStrokedShape(path(boundary));
        permitted.add(new Area(border));
        outside.subtract(permitted);
        if(!outside.isEmpty()) throw invalid();
    }
    private Area area(List<Point> polygon) {
        return new Area(path(polygon));
    }
    private Path2D.Double path(List<Point> polygon) {
        var path=new Path2D.Double(); path.moveTo(polygon.getFirst().x(),polygon.getFirst().y());
        for(int i=1;i<polygon.size();i++) path.lineTo(polygon.get(i).x(),polygon.get(i).y());
        path.closePath(); return path;
    }
    private boolean inside(Point p,List<Point> polygon) {
        boolean result=false;
        for(int i=0,j=polygon.size()-1;i<polygon.size();j=i++) {
            var a=polygon.get(j);var b=polygon.get(i);
            if(onSegment(a,b,p)) return true;
            if((a.y()>p.y())!=(b.y()>p.y()) && p.x()<(b.x()-a.x())*(p.y()-a.y())/(b.y()-a.y())+a.x()) result=!result;
        }
        return result;
    }
    private double cross(Point a,Point b,Point c) { return (b.x()-a.x())*(c.y()-a.y())-(b.y()-a.y())*(c.x()-a.x()); }
    private boolean onSegment(Point a,Point b,Point p) { return Math.abs(cross(a,b,p))<EPS && p.x()>=Math.min(a.x(),b.x())-EPS && p.x()<=Math.max(a.x(),b.x())+EPS && p.y()>=Math.min(a.y(),b.y())-EPS && p.y()<=Math.max(a.y(),b.y())+EPS; }
    private boolean properCross(Point a,Point b,Point c,Point d) { return cross(a,b,c)*cross(a,b,d)<0 && cross(c,d,a)*cross(c,d,b)<0; }
    private boolean intersects(Point a,Point b,Point c,Point d) { return properCross(a,b,c,d) || onSegment(a,b,c) || onSegment(a,b,d) || onSegment(c,d,a) || onSegment(c,d,b); }
    private ApiProblem invalid() { return new ApiProblem(HttpStatus.BAD_REQUEST,"INVALID_LAYOUT","배치의 좌표·번호·객체 참조를 확인해 주세요.",Map.of()); }
    private record Point(double x,double y) { }
}
