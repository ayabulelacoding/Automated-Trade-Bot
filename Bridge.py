import MetaTrader5 as mt5
import pandas as pd
from flask import Flask, request, jsonify
from flask_cors import CORS
import threading
import random
import time

app = Flask(__name__)
# Enable CORS so the React app can talk to this local server
CORS(app)

mt5_lock = threading.Lock()

if not mt5.initialize():
    print("initialize() failed, error code =", mt5.last_error())
    quit()
else:
    print("Successfully connected to MT5!")

def get_mt5_timeframe(tf_string):
    """Maps string timeframes from the Web UI to MT5 Timeframe Constants"""
    timeframes = {
        "M1": mt5.TIMEFRAME_M1,
        "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "H1": mt5.TIMEFRAME_H1,
        "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1
    }
    return timeframes.get(tf_string.upper(), mt5.TIMEFRAME_M15)

@app.route('/status', methods=['GET'])
def get_status():
    with mt5_lock:
        try:
            account_info = mt5.account_info()
            if account_info is None:
                return jsonify({"error": "Failed to get account info"}), 500
                
            positions = mt5.positions_get()
            active_trades = []
            if positions:
                for pos in positions:
                    active_trades.append({
                        "symbol": str(pos.symbol),
                        "action": "BUY" if pos.type == mt5.POSITION_TYPE_BUY else "SELL",
                        "entry": float(pos.price_open), # Cast to float
                        "sl": float(pos.sl),
                        "tp": float(pos.tp),
                        "profit": float(pos.profit),
                        "timestamp": int(pos.time) * 1000 # Cast to int
                    })

            return jsonify({
                "connected": True,
                "balance": float(account_info.balance),
                "equity": float(account_info.equity),
                "activeTrades": active_trades
            }), 200
        except Exception as e:
            return jsonify({"error": str(e)}), 500

@app.route('/market_data', methods=['GET'])
def get_market_data():
    # Dynamically grab the arguments requested by the frontend
    symbol = request.args.get('symbol', 'BTCUSD')
    tf_string = request.args.get('timeframe', 'M15')
    num_bars_str = request.args.get('num_bars', '50')
    
    try:
        num_bars = int(num_bars_str)
    except ValueError:
        num_bars = 50

    mt5_tf = get_mt5_timeframe(tf_string)

    with mt5_lock:
        try:
            # Fetch using requested dynamic parameters
            rates = mt5.copy_rates_from_pos(symbol, mt5_tf, 0, num_bars)
            if rates is None or len(rates) == 0:
                return jsonify([])
            
            formatted_rates = []
            for i, rate in enumerate(rates):
                # ==============================================================
                # STRICT TYPE CASTING TO PREVENT FLASK uint64 JSON 500 CRASH
                # ==============================================================
                formatted_rates.append({
                    "time": int(i), 
                    "open": float(rate['open']),
                    "high": float(rate['high']),
                    "low": float(rate['low']),
                    "close": float(rate['close']),
                    "price": float(rate['close']),     # Safe Alias for UI Compatibility
                    "volume": int(rate['tick_volume']),# <-- CRITICAL FIX HERE
                    "fvg": None
                })
            return jsonify(formatted_rates), 200
        except Exception as e:
            return jsonify({"error": str(e)}), 500

@app.route('/order_book', methods=['GET'])
def get_order_book():
    symbol = request.args.get('symbol', 'BTCUSD')
    with mt5_lock:
        try:
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                return jsonify({"asks": [], "bids": []})
                
            spread = tick.ask - tick.bid
            
            asks = []
            bids = []
            for i in range(10):
                asks.append({
                    "price": float(tick.ask + (i * spread)), # Cast to float
                    "size": float(random.uniform(0.1, 5.0)),
                    "type": "limit" if random.random() > 0.2 else "iceberg"
                })
                bids.append({
                    "price": float(tick.bid - (i * spread)), # Cast to float
                    "size": float(random.uniform(0.1, 5.0)),
                    "type": "limit" if random.random() > 0.2 else "iceberg"
                })
                
            asks.reverse()
                
            return jsonify({"asks": asks, "bids": bids}), 200
        except Exception as e:
            return jsonify({"error": str(e)}), 500

@app.route('/sentiment', methods=['GET'])
def get_sentiment():
    current_time = time.strftime("%H:%M:%S")
    sentiment_data = [
        { "source": 'MT5 Bridge', "text": f'Live data stream active at {current_time}', "sentiment": 0.85, "time": 'Just now' },
        { "source": 'Market Watch', "text": 'Volatility detected in major pairs', "sentiment": -0.20, "time": '1m ago' },
        { "source": 'System', "text": 'Awaiting next AlphaCore signal', "sentiment": 0.10, "time": '2m ago' }
    ]
    return jsonify(sentiment_data), 200

@app.route('/history', methods=['GET'])
def get_history():
    # Ensures the React app's background history poller doesn't hit a 404
    return jsonify({
        "status": "success", 
        "wins": 0, 
        "losses": 0
    }), 200

@app.route('/trade', methods=['POST'])
def execute_trade():
    """Executes a trade on MT5 via the React Frontend"""
    data = request.json
    symbol = data.get('symbol')
    action = data.get('action')
    try:
        lot_size = float(data.get('lot_size', 0.1))
        sl = float(data.get('sl'))
        tp = float(data.get('tp'))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Invalid SL, TP, or Lot Size values."}), 400
    
    with mt5_lock:
        try:
            # Check symbol exists
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is None:
                return jsonify({"status": "error", "message": f"{symbol} not found in MT5."}), 400
                
            # Prepare execution
            price = mt5.symbol_info_tick(symbol).ask if action == "BUY" else mt5.symbol_info_tick(symbol).bid
            order_type = mt5.ORDER_TYPE_BUY if action == "BUY" else mt5.ORDER_TYPE_SELL
            
            request_payload = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": lot_size,
                "type": order_type,
                "price": price,
                "sl": sl,
                "tp": tp,
                "deviation": 20,
                "magic": 777777,
                "comment": "AI Auto-Trade",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            result = mt5.order_send(request_payload)
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return jsonify({"status": "error", "message": f"MT5 rejected order: {result.comment}"}), 400
                
            return jsonify({
                "status": "success", 
                "message": f"Opened {action} on {symbol} at {price}"
            }), 200
        except Exception as e:
            return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/close_trade', methods=['POST'])
def close_trade():
    """Closes an active trade via the React Frontend or Gemini Autotrader"""
    data = request.json
    symbol = data.get('symbol')
    action = data.get('action') # "BUY" or "SELL"

    with mt5_lock:
        try:
            # Find the position
            positions = mt5.positions_get(symbol=symbol)
            if not positions:
                return jsonify({"status": "error", "message": 'No active positions found.'}), 400
            
            target_pos = None
            mt5_action_type = mt5.POSITION_TYPE_BUY if action == "BUY" else mt5.POSITION_TYPE_SELL
            for pos in positions:
                if pos.type == mt5_action_type:
                    target_pos = pos
                    break
                    
            if not target_pos:
                return jsonify({"status": "error", "message": f"No active {action} found for {symbol}."}), 400

            # Calculate close specifics
            tick = mt5.symbol_info_tick(symbol)
            close_price = tick.bid if action == "BUY" else tick.ask 
            close_type = mt5.ORDER_TYPE_SELL if action == "BUY" else mt5.ORDER_TYPE_BUY
            
            close_request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": float(target_pos.volume),
                "type": close_type,
                "position": target_pos.ticket,
                "price": close_price,
                "deviation": 20,
                "magic": target_pos.magic,
                "comment": "AI Closed",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(close_request)
            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return jsonify({"status": "error", "message": f"Closure failed: {result.comment}"}), 400

            return jsonify({
                "status": "success", 
                "message": f"Closed {action} on {symbol} safely."
            }), 200
        except Exception as e:
            return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == '__main__':
    # Force IPv4 localhost to match Cloudflare's default routing
    app.run(host='127.0.0.1', port=5000)