-- Corner Lab: pick a corner, drive it, get put back at the start, repeat.
--
-- Every run goes through three states:
--   hold  -> car is pinned at the spawn point until the driver is ready
--   drive -> car is released at a fixed speed; the clock runs between the two lines
--   idle  -> nothing selected, the app leaves the car alone
--
-- The respawn approach (setCarPosition + setCarVelocity + engageGear, with a pinned
-- countdown and tyre temperature reset) is adapted from AC Corner Practice by
-- Piotr Mikosz, MIT licence: https://github.com/MikoSh95/ac-corner-practice

local data = require('corners')
local technique = require('technique')
local sim = ac.getSim()

local WINDOW = 10           -- consistency is judged over this many runs
local CLOSE_ENOUGH = 0.2    -- seconds off your best that still counts as consistent
local TARGET = 8            -- this many out of WINDOW = move on
local CAR_HALF_WIDTH = 0.9  -- car centre may be this far past the edge: two wheels still on

local READY_STEER = 20      -- steering wheel degrees either side of straight
local READY_GAS = 0.5

local settings = ac.storage {
  auto = false,      -- true = launch after the pause without waiting for the driver
  hold = 0.5,        -- shortest time pinned before release
  speedOffset = 0,   -- km/h added to every corner's entry speed
  gearOffset = 0,    -- for cars geared differently from the MX5 Cup
}
local restartButton = ac.ControlButton('__APP_CORNERLAB_RESTART')

local corner = nil          -- selected corner, or nil
local state = 'idle'
local run = {}              -- data for the current attempt
local stats = nil           -- best and recent times for this corner + car + entry conditions
local message = nil
local startFuel = nil

----------------------------------------------------------------------
-- Stats
----------------------------------------------------------------------

-- Times are only comparable when the car and entry conditions match, so those are part of the key.
local function statsKey()
  return string.format('best_%s_%s_%d_%d', corner.id, ac.getCarID(0), settings.speedOffset, settings.gearOffset)
end

local function loadStats()
  local key = statsKey()
  if not stats or stats.key ~= key then
    stats = { key = key, best = tonumber(ac.storage[key] or ''), recent = {} }
  end
end

local function record(time, clean)  -- time = nil for a failed run
  table.insert(stats.recent, { time = time, clean = clean })
  if #stats.recent > WINDOW then table.remove(stats.recent, 1) end
  if time and clean and (not stats.best or time < stats.best) then  -- a messy run cannot set the best
    stats.best = time
    ac.storage[stats.key] = string.format('%.4f', time)
  end
end

local function consistentRuns()
  local n = 0
  for _, r in ipairs(stats.recent) do
    if r.time and r.clean and r.time - stats.best <= CLOSE_ENOUGH then n = n + 1 end
  end
  return n
end

----------------------------------------------------------------------
-- Position on the corner
----------------------------------------------------------------------

local function pointAt(s)
  local pts = corner.pts
  for i = 2, #pts do
    if pts[i][1] >= s then
      local a, b = pts[i - 1], pts[i]
      local t = (s - a[1]) / (b[1] - a[1])
      return i, a[2] + (b[2] - a[2]) * t, a[3] + (b[3] - a[3]) * t, a[4] + (b[4] - a[4]) * t
    end
  end
end

-- Distance along the corner, distance from its centre, and road heading. Only searches near the
-- last known point: it is cheap, and it cannot jump across to the other side of a hairpin.
local function locate(x, z)
  local pts, best, bestIndex = corner.pts, math.huge, run.index
  for i = math.max(1, run.index - 10), math.min(#pts, run.index + 30) do
    local dx, dz = x - pts[i][2], z - pts[i][3]
    local d = dx * dx + dz * dz
    if d < best then best, bestIndex = d, i end
  end
  run.index = bestIndex
  local p = pts[bestIndex]
  local fx, fz = math.sin(p[4]), math.cos(p[4])
  local dx, dz = x - p[2], z - p[3]
  return p[1] + dx * fx + dz * fz, math.abs(dx * fz - dz * fx), p[4]
end

----------------------------------------------------------------------
-- Respawn
----------------------------------------------------------------------

local function entryGear()
  local car = ac.getCar(0)
  return math.max(1, math.min(car.gearCount or 6, corner.gear + settings.gearOffset))
end

local function resetTyresAndFuel()
  -- Same tyre temperature and fuel every run. Otherwise run 30 is a different test from run 1.
  local car = ac.getCar(0)
  for i = 0, 3 do
    local ok, optimum = pcall(function() return car.wheels[i].tyreOptimumTemperature end)
    local temp = ok and tonumber(optimum) or 0
    if temp < 40 or temp > 130 then temp = 80 end
    for _, part in ipairs({ 1, 2, 4, 8 }) do  -- inner, middle, outer, core
      pcall(physics.setTyresTemperature, 0, i, temp, part)
    end
  end
  if startFuel then pcall(physics.setCarFuel, 0, startFuel) end
end

local function pinCar()
  physics.setCarPosition(0, run.pos, run.back)
  physics.setCarVelocity(0, vec3(0, 0, 0))
end

local function stop(reason)
  state, corner, message = 'idle', nil, reason
end

local function respawn(afterMistake)
  if not (physics.setCarPosition and physics.setCarVelocity and physics.engageGear) then
    return stop('Your Custom Shaders Patch is too old to respawn the car. Update it to 0.3 or newer.')
  end
  loadStats()
  local index, x, z, h = pointAt(corner.spawn)
  local forward = vec3(math.sin(h), 0, math.cos(h))
  run = {
    index = index,
    pos = vec3(x, 0.05, z),
    forward = forward,
    back = vec3(-forward.x, 0, -forward.z),  -- setCarPosition expects the direction of the car's tail
    timer = settings.hold,
    clock = 0,
    slow = 0,
    technique = technique.new(),
    -- After a mistake the gas has to be lifted and pressed again, so a foot still on the floor from
    -- the last run cannot launch the car. After a good run you can stay flat out and it just loops.
    needLift = afterMistake,
  }
  local ok, err = pcall(pinCar)
  if not ok then return stop('Respawn failed: ' .. tostring(err)) end
  state = 'hold'
end

-- What the driver still has to do before the car is let go, or nil when ready.
local function waitingFor()
  if settings.auto then return nil end
  local car = ac.getCar(0)
  if run.needLift then
    if car.gas > 0.1 then return 'Lift off the gas' end
    run.needLift = false
  end
  if math.abs(car.steer) > READY_STEER then return 'Straighten the wheel' end
  if car.gas < READY_GAS then return 'Press the gas to go' end
end

local function release()
  loadStats()  -- the sliders may have moved while the car was waiting
  local speed = math.max(30, corner.speed + settings.speedOffset) / 3.6
  physics.setCarPosition(0, run.pos, run.back)
  physics.setCarVelocity(0, vec3(run.forward.x * speed, 0, run.forward.z * speed))
  physics.engageGear(0, entryGear())
  resetTyresAndFuel()
  run.gearCheck = 0.25
  run.settle = 0.15
  state = 'drive'
end

----------------------------------------------------------------------
-- Driving
----------------------------------------------------------------------

local function judgeRun()
  local clean, headline, advice = technique.judge(run.technique, corner.bends)
  stats.clean, stats.headline, stats.advice = clean, headline, advice
  stats.details = technique.details(run.technique)
  return clean
end

local function fail(reason)
  -- Mistakes before the start line are usually respawn trouble, so they do not count.
  if run.timing then
    if judgeRun() then
      -- Nothing looked forced, yet it still went wrong, so do not praise it.
      stats.headline, stats.advice = 'Did not finish', 'Slow down a little earlier and finish the run first.'
    end
    stats.clean = false
    record(nil, false)
  end
  message = reason
  respawn(true)
end

local function finish(time)
  local previous = stats.best
  local clean = judgeRun()
  record(time, clean)
  message = nil
  stats.last = time
  stats.delta = clean and previous and time - previous or nil
  respawn(false)
end

local function drive(dt)
  local car = ac.getCar(0)

  -- Moving the car can knock it into neutral. Put the gear back once, but never fight a real shift.
  if run.gearCheck then
    run.gearCheck = run.gearCheck - dt
    if run.gearCheck <= 0 then
      run.gearCheck = nil
      if car.gear == 0 then physics.engageGear(0, entryGear()) end
    end
  end

  -- The move can take a moment to reach the physics engine. Until then the position is stale.
  run.settle = run.settle - dt
  if run.settle > 0 then return end

  local s, lateral, heading = locate(car.position.x, car.position.z)
  local previous = run.s or s
  run.s = s

  -- A frame rarely lands exactly on a line, so work out how far through the frame it was crossed.
  if not run.timing then
    if previous < corner.start and s >= corner.start then
      run.timing = true
      run.clock = dt * (s - corner.start) / (s - previous)
    end
  elseif s >= corner.finish and s > previous then
    return finish(run.clock + dt * (corner.finish - previous) / (s - previous))
  else
    run.clock = run.clock + dt
  end

  if run.timing then
    local where = s < corner.turnIn and 'before' or s <= corner.cornerEnd and 'corner'
      or s <= corner.cornerEnd + 40 and 'exit'
    if where then technique.sample(run.technique, car, where, dt) end
  end

  if lateral > data.halfWidth + CAR_HALF_WIDTH then return fail('Off the road') end
  if car.look.x * math.sin(heading) + car.look.z * math.cos(heading) < -0.2 then return fail('Spun') end
  run.slow = car.speedKmh < 10 and run.slow + dt or 0
  if run.slow > 1.5 then return fail('Stopped') end
end

function script.update(dt)
  if state == 'idle' or sim.isPaused or dt <= 0 then return end
  if sim.isInMainMenu or sim.isReplayActive then return stop('Stopped. Pick a corner to start again.') end
  if restartButton:pressed() then
    message = 'Restarted'
    return respawn(true)
  end

  if state == 'hold' then
    run.timer = run.timer - dt
    run.waiting = waitingFor()
    if run.timer <= 0 and not run.waiting then release() else pinCar() end
  else
    drive(dt)
  end
end

----------------------------------------------------------------------
-- Window
----------------------------------------------------------------------

local GREEN, YELLOW, RED = rgbm(0.35, 0.85, 0.45, 1), rgbm(1, 0.8, 0.3, 1), rgbm(1, 0.4, 0.35, 1)

local function start(c)
  corner, message = c, nil
  startFuel = startFuel or ac.getCar(0).fuel
  respawn(false)
end

local function drawResults()
  if state == 'hold' and run.waiting then
    ui.pushFont(ui.Font.Title)
    ui.textColored(run.waiting, YELLOW)
    ui.popFont()
  end
  ui.pushFont(ui.Font.Huge)
  ui.text(stats.last and string.format('%.2f', stats.last) or '--.--')
  ui.popFont()

  if stats.delta and stats.delta < 0 then
    ui.textColored(string.format('New best, %.2f quicker', -stats.delta), GREEN)
  elseif stats.last and stats.best then
    ui.textColored(string.format('Best %.2f   (%+.2f)', stats.best, stats.last - stats.best),
      stats.last - stats.best <= CLOSE_ENOUGH and GREEN or YELLOW)
  else
    ui.text(stats.best and string.format('Best %.2f', stats.best)
      or stats.last and 'No clean run yet' or 'Set your first time')
  end
  if message then ui.textColored(message, RED) end

  if stats.headline then
    ui.offsetCursorY(8)
    ui.textColored(stats.headline, stats.clean and GREEN or YELLOW)
    ui.textWrapped(stats.advice)
  end

  ui.offsetCursorY(8)
  local n = consistentRuns()
  ui.text(string.format('Clean and consistent: %d of last %d', n, WINDOW))
  if n >= TARGET then ui.textColored('Locked in. Try another corner or car.', GREEN) end
  if not stats.headline then
    ui.offsetCursorY(8)
    ui.textWrapped(corner.tip)
  end
end

function script.windowMain()
  if ac.getTrackID() ~= data.track then
    ui.textWrapped('Load the "Corner Lab" track in Practice to use this app.')
    return
  end
  if sim.isInMainMenu then
    ui.textWrapped('Click the steering wheel icon to get in the car, then pick a corner.')
    return
  end

  for _, c in ipairs(data.corners) do
    local label = (corner == c and '> ' or '') .. c.name .. '##' .. c.id
    if ui.button(label, vec2(-0.1, 28)) then start(c) end
  end
  ui.offsetCursorY(8)

  if corner then
    if ui.button('Stop', vec2(-0.1, 28)) then stop(nil) return end
    ui.offsetCursorY(8)
    drawResults()
  elseif message then
    ui.textWrapped(message)
  else
    ui.textWrapped('Pick a corner. It repeats until you press Stop.')
  end
end

function script.windowSettings()
  ui.text('Restart button (wheel or keyboard):')
  restartButton:control(vec2(-0.1, 0))
  ui.offsetCursorY(8)
  if ui.checkbox('Launch automatically', settings.auto) then settings.auto = not settings.auto end
  settings.hold = ui.slider('##hold', settings.hold, 0, 3, 'Pause before each run: %.1f s')
  settings.speedOffset = math.floor(ui.slider('##speed', settings.speedOffset, -50, 50, 'Entry speed: %+.0f km/h') + 0.5)
  settings.gearOffset = math.floor(ui.slider('##gear', settings.gearOffset, -2, 2, 'Entry gear: %+.0f') + 0.5)
  ui.offsetCursorY(8)
  if corner and stats and ui.button('Forget best time for this corner', vec2(-0.1, 0)) then
    ac.storage[stats.key] = ''
    stats = { key = stats.key, recent = {} }  -- same key, in case a run is under way
  end
  if stats and stats.details then
    ui.offsetCursorY(8)
    ui.text('Last run:')
    ui.text(stats.details)
  end
end
