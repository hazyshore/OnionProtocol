using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEditor.Build.Reporting;
using UnityEngine;
using System.IO;

public static class PreviewBuild {
    public static void Build() {
        string destination = System.Environment.GetEnvironmentVariable("OP_PLAYER");
        if (string.IsNullOrEmpty(destination)) throw new System.Exception("OP_PLAYER is required");
        Directory.CreateDirectory(Path.GetDirectoryName(destination));
        var scene=EditorSceneManager.NewScene(NewSceneSetup.EmptyScene,NewSceneMode.Single);
        new GameObject("Onion Preview").AddComponent<PreviewPlayer>();
        const string scenePath="Assets/Preview.unity";
        if (!EditorSceneManager.SaveScene(scene,scenePath)) throw new System.Exception("Cannot save scene");
        PlayerSettings.companyName="OnionProtocol";
        PlayerSettings.productName="Onion Preview Lab";
        PlayerSettings.defaultScreenWidth=960;
        PlayerSettings.defaultScreenHeight=800;
        PlayerSettings.resizableWindow=true;
        PlayerSettings.fullScreenMode=FullScreenMode.Windowed;
        PlayerSettings.colorSpace=ColorSpace.Linear;
        PlayerSettings.SetScriptingBackend(UnityEditor.Build.NamedBuildTarget.Standalone,ScriptingImplementation.Mono2x);
        var result=BuildPipeline.BuildPlayer(new[]{scenePath},destination,BuildTarget.StandaloneWindows64,BuildOptions.None);
        if(result.summary.result!=BuildResult.Succeeded)throw new System.Exception("Player build failed");
        // Game types used by runtime-loaded plugins reference uGUI, even in batch mode.
        string data=Path.Combine(Path.GetDirectoryName(destination),Path.GetFileNameWithoutExtension(destination)+"_Data");
        if(!File.Exists(Path.Combine(data,"Managed","UnityEngine.UI.dll")))
            throw new System.Exception("UnityEngine.UI.dll missing from plugin host");
    }
}
