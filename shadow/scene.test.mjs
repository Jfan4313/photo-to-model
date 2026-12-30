import assert from 'node:assert/strict'
import {locationOf,footprint,areaStats} from './scene-math.mjs'
import {solar} from '../solar.mjs'

const site=locationOf(32649,[500000,0,0])
assert(Math.abs(site.lat-0)<1e-5)
assert(Math.abs(site.lon-111)<1e-5)
assert.equal(locationOf(4326,[0,0,0]),null)
assert.equal(locationOf(32649,null),null)
const morning=solar('2026-12-22',480,site.lat,site.lon,site.meridian)
const evening=solar('2026-12-22',960,site.lat,site.lon,site.meridian)
assert(morning.e>0&&evening.e<0&&morning.n<0&&evening.n<0)
assert(morning.alt>0&&morning.az>90)
assert(solar('2026-06-21',720,site.lat,site.lon,site.meridian).alt>60)
assert(solar('2026-12-22',60,site.lat,site.lon,site.meridian).alt<0)
const grid=footprint([[2,-1],[6,-1],[6,2],[4,2],[4,1],[2,1]])
assert.equal(grid.indices.length*grid.step**2,10)
const pixels=new Uint8Array(grid.width*grid.height*4)
for(const i of grid.indices)pixels.set(i%2?[255,0,0,255]:[0,255,0,255],i*4)
assert.deepEqual(areaStats(grid,pixels),{lit:5,shade:5,missing:0,pct:50})
pixels.fill(0)
assert.deepEqual(areaStats(grid,pixels),{lit:0,shade:0,missing:10,pct:null})
console.log('PASS UTM position, summer/winter, east/west, concave footprint and missing pixels')
