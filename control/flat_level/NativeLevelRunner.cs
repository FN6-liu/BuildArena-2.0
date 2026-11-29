using System;
using UnityEngine;
using UnityEngine.SceneManagement;
using ModStorage = Modding.ModIO;

namespace BuildArenaFlatLevel
{
    public sealed class NativeLevelRunner : MonoBehaviour
    {
        private const string RequestFile = "native_level_request.json";
        private const string StatusFile = "native_level_status.json";
        private const string Protocol = "buildarena.native_level.v1";
        private const string Scene = "MasterSceneMultiplayer";

        [Serializable]
        private sealed class Request
        {
            public string schema = null;
            public string token = null;
            public string action = null;
            public string level_name = null;
            public string level_xml = null;
        }

        [Serializable]
        private sealed class Status
        {
            public string schema = Protocol;
            public string token;
            public string state;
            public string error;
            public string scene;
            public string level_name;
            public string environment;
        }

        private string lastRequest;
        private float nextPoll;

        private void Update()
        {
            if (Time.realtimeSinceStartup < nextPoll) return;
            nextPoll = Time.realtimeSinceStartup + 0.1f;
            try
            {
                if (!ModStorage.ExistsFile(RequestFile, true)) return;
                string text = ModStorage.ReadAllText(RequestFile, true);
                if (lastRequest == text) return;
                Request request = JsonUtility.FromJson<Request>(text);
                if (request == null) return;
                if (request.action == "load" && SceneManager.GetActiveScene().name == Scene
                    && (NetworkAuxAddPiece.Instance == null || !NetworkAuxAddPiece.Instance.receivedGameState))
                    return;
                lastRequest = text;
                try
                {
                    Execute(request);
                    WriteStatus(request.token, "ok", "");
                }
                catch (Exception error)
                {
                    WriteStatus(request.token, "error", error.Message);
                }
            }
            catch (Exception error)
            {
                Debug.LogWarning("[BuildArenaFlatLevel] " + error.Message);
            }
        }

        private static void Execute(Request request)
        {
            if (request.schema != Protocol || string.IsNullOrEmpty(request.token))
                throw new ArgumentException("Invalid native-level request.");
            if (request.action == "enter")
            {
                if (SceneManager.GetActiveScene().name != "TITLE SCREEN")
                    throw new InvalidOperationException("Enter the title screen before starting the local editor.");
                BesiegeEntryPoint.CreateEntryPoint(new Arguments(new[] { "+dedicated", "3", "+leveleditor_only" }));
                return;
            }
            if (SceneManager.GetActiveScene().name != Scene || !StatMaster.isHosting
                || !PlayerData.hasLocalPlayer || Playerlist.Players.Count != 1)
                throw new InvalidOperationException("Open the local one-player level editor first.");

            LevelEditor editor = LevelEditor.Instance;
            if (request.action == "load")
            {
                if (string.IsNullOrEmpty(request.level_name) || string.IsNullOrEmpty(request.level_xml))
                    throw new ArgumentException("The level needs a name and XML.");
                NetworkAuxAddPiece.Instance.LoadLevel(request.level_xml, request.level_name, true);
                if (editor.Settings.Name != request.level_name
                    || editor.Settings.Environment != LevelSettings.LevelEnvironment.None)
                    throw new InvalidOperationException("The game did not load the requested blank-environment level.");
                return;
            }

            if (editor.Settings.Name != request.level_name)
                throw new InvalidOperationException("The requested level is no longer active.");
            var controls = FindObjectOfType<NetworkAddPiece>();
            if (controls == null || PlayerData.localPlayer.isSpectator || PlayerData.localPlayer.machine == null)
                throw new InvalidOperationException("The local player has no machine to simulate.");
            var machine = PlayerData.localPlayer.machine;
            if (request.action == "start")
            {
                if (Machine.Active() != machine)
                    throw new InvalidOperationException("The ToolKit and editor do not share the active machine.");
                if (!machine.isSimulating) controls.TogglePlayMode(BesiegePlayMode.GlobalSimulation);
            }
            else if (request.action == "stop")
            {
                if (machine.isSimulating) controls.TogglePlayMode(BesiegePlayMode.BuildMode);
            }
            else throw new ArgumentException("Unknown native-level command: " + request.action);
        }

        private static void WriteStatus(string token, string state, string error)
        {
            LevelEditor editor = LevelEditor.Instance;
            var status = new Status {
                token = token, state = state, error = error,
                scene = SceneManager.GetActiveScene().name,
                level_name = editor != null && editor.Settings != null ? editor.Settings.Name : "",
                environment = editor != null && editor.Settings != null ? editor.Settings.Environment.ToString() : ""
            };
            ModStorage.WriteAllText(StatusFile, JsonUtility.ToJson(status), true);
        }
    }
}
