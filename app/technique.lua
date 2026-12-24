-- Decides whether a corner was driven cleanly or forced, from what the tyres and the driver did.
-- It never looks at the time, so a quick but messy run is still called messy.
--
-- Angles are tyre slip in degrees. Most AC tyres grip best somewhere around 6-9, so the limits sit
-- just past that and mostly compare front with rear, which holds up better from car to car.

local FRONT_SLIP, FRONT_MORE_THAN_REAR = 9, 3
local REAR_SLIP, REAR_MORE_THAN_FRONT = 10, 4
local BOTH_SLIP = 12
local SLIDE_SHARE = 0.2     -- share of the corner spent sliding before it counts as forced
local LOCK_RATIO, LOCK_TIME = -0.25, 0.2
local HAND_REVERSAL = 12    -- steering wheel degrees; smaller wobbles are ignored
local EASY_SLIP = 4         -- never working the front tyres harder than this = grip left over

local M = {}

function M.new()
  return { time = 0, front = 0, rear = 0, both = 0, lock = 0, lockNow = 0,
    reversals = 0, lifts = 0, peakGas = 0, slip = 0, peakSlip = 0 }
end

-- where: 'before', 'corner' or 'exit'
function M.sample(t, car, where, dt)
  local w = car.wheels
  local front = (math.abs(w[0].slipAngle) + math.abs(w[1].slipAngle)) / 2
  local rear = (math.abs(w[2].slipAngle) + math.abs(w[3].slipAngle)) / 2

  if car.brake > 0.3 and math.min(w[0].slipRatio, w[1].slipRatio) < LOCK_RATIO then
    t.lockNow = t.lockNow + dt
    t.lock = math.max(t.lock, t.lockNow)
  else
    t.lockNow = 0
  end
  if where == 'before' then return end

  if where == 'corner' then
    t.time = t.time + dt
    if front > BOTH_SLIP and rear > BOTH_SLIP then t.both = t.both + dt
    elseif front > FRONT_SLIP and front - rear > FRONT_MORE_THAN_REAR then t.front = t.front + dt
    elseif rear > REAR_SLIP and rear - front > REAR_MORE_THAN_FRONT then t.rear = t.rear + dt end
    -- Smoothed, so one bump does not look like hard cornering.
    t.slip = t.slip + (front - t.slip) * math.min(1, dt / 0.3)
    t.peakSlip = math.max(t.peakSlip, t.slip)
  end

  -- Count each time the hands change direction by a real amount.
  local steer = car.steer
  t.turn = t.turn or steer
  if not t.direction then
    if math.abs(steer - t.turn) > HAND_REVERSAL then
      t.direction = steer > t.turn and 1 or -1
      t.turn = steer
    end
  elseif (steer - t.turn) * t.direction > 0 then
    t.turn = steer
  elseif (t.turn - steer) * t.direction > HAND_REVERSAL then
    t.direction, t.turn, t.reversals = -t.direction, steer, t.reversals + 1
  end

  -- Committed to the throttle, then had to come back off it.
  -- Not counted while the clutch is in, because that is just an upshift.
  if car.gas > t.peakGas then t.peakGas = car.gas end
  if t.peakGas > 0.6 and car.gas < t.peakGas - 0.35 and car.clutch > 0.9 then
    t.liftTime = (t.liftTime or 0) + dt
    if t.liftTime > 0.15 then t.lifts, t.peakGas, t.liftTime = t.lifts + 1, car.gas, 0 end
  else
    t.liftTime = 0
  end
end

-- Returns clean (true/false), a headline and one thing to try. bends = number of arcs in the corner.
function M.judge(t, bends)
  local total = math.max(t.time, 0.1)
  if t.lock > LOCK_TIME then
    return false, 'Forced: front brakes locked', 'Brake a little softer, or ease off sooner as you slow.'
  end
  if t.both / total > SLIDE_SHARE then
    return false, 'Forced: the whole car was sliding', 'Go in slower. The tires were past their grip.'
  end
  if t.front / total > SLIDE_SHARE then
    return false, 'Forced: front tires sliding', 'Go in slower and turn the wheel less. More steering will not help here.'
  end
  if t.rear / total > SLIDE_SHARE then
    return false, 'Forced: rear tires sliding', 'Release the brake more gently, and squeeze the gas on slower.'
  end
  if t.lifts > 0 then
    return false, 'Forced: had to lift off the gas', 'Wait a moment longer before the gas, then keep it on.'
  end
  -- One reversal per bend is just turning in and unwinding. Allow one small correction on top.
  if t.reversals - bends >= 2 then
    return false, 'Forced: too many steering corrections', 'Go in slightly slower and aim for one smooth turn.'
  end
  if t.time > 0 and t.peakSlip < EASY_SLIP then
    return true, 'Clean, with grip to spare', 'You can carry more speed into this corner.'
  end
  return true, 'Clean', 'Same again, a touch quicker.'
end

function M.details(t)
  local total = math.max(t.time, 0.1)
  return string.format('Sliding: front %.0f%%, rear %.0f%%, all %.0f%%\nPeak front slip: %.1f deg\nSteering changes: %d, lifts: %d\nLongest front lock: %.2f s',
    t.front / total * 100, t.rear / total * 100, t.both / total * 100, t.peakSlip, t.reversals, t.lifts, t.lock)
end

return M
